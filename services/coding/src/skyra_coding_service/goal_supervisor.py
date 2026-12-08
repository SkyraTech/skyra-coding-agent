"""Bounded recovery of already-approved, undispatched investigation work.

The supervisor cannot approve goals, replay generating turns, run tests or write
source. Canonical GoalRuns validation remains authoritative on every attempt.
"""
from contextlib import closing, contextmanager
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
import time

try:
    from jarvis_core import Core
except ImportError:
    Core = None

from .store.coding_store import CodingStore
from .responses import parse_object
from .goal_runs import ID
from .errors import Conflict as LocalConflict

try:
    from jarvis_core.errors import Conflict as JarvisConflict
    CONFLICT_ERRORS = (LocalConflict, JarvisConflict)
except ImportError:
    CONFLICT_ERRORS = (LocalConflict,)

_CANDIDATES_SQL = """SELECT m.id,m.conversation,m.content,p.owner
    FROM messages m
    JOIN conversations c ON c.id=m.conversation JOIN projects p ON p.id=c.project
    WHERE m.id>? AND p.owner IN (SELECT value FROM json_each(?))
    AND role='tool' AND length(content)<=16000
    AND CASE WHEN json_valid(content) THEN json_extract(content,'$.kind')='coding.goal_started' ELSE 0 END
    AND CASE WHEN json_valid(content) THEN json_type(content,'$.deadline') IN ('integer','real')
    AND json_extract(content,'$.deadline')>? ELSE 0 END ORDER BY m.id LIMIT ?"""

_CODING_STORE_CANDIDATES_SQL = """SELECT m.id,m.conversation,m.content,p.owner,p.id AS project
    FROM messages m
    JOIN conversations c ON c.id=m.conversation JOIN projects p ON p.id=c.project
    LEFT JOIN coding_runs r ON r.id = CASE WHEN json_valid(m.content) THEN json_extract(m.content, '$.run_id') ELSE NULL END
      AND r.project = p.id
    WHERE m.id>? AND p.owner IN (SELECT value FROM json_each(?))
    AND role='tool' AND length(content)<=16000
    AND CASE WHEN json_valid(content) THEN json_extract(content,'$.kind')='coding.goal_started' ELSE 0 END
    AND (r.id IS NULL OR r.state NOT IN ('ready_for_review','failed','cancelled'))
    ORDER BY m.id LIMIT ?"""


def _authoritative_goal_turns(core, actor, chat, run):
    """Find active model turns strictly and authoritatively belonging to goal run."""
    turns = []
    # 1. Inspect reserved round records for this specific goal run
    try:
        from .goal_runs import round_records
        rounds = round_records(core, chat, run)
        for r in rounds:
            t_id = r.get("turn_id")
            if t_id and r.get("state") in {"planned", "generating"}:
                turn_rec = core.model_turn(actor, t_id)
                if (
                    turn_rec
                    and turn_rec.get("conversation") == chat
                    and turn_rec.get("state") in {"planned", "generating"}
                ):
                    req_id = turn_rec.get("request_id", "")
                    if req_id.startswith(f"goal-turn:{run}:"):
                        turns.append(t_id)
    except Exception:
        pass

    # 2. Also inspect model_turns directly for any turn with this exact goal-turn request_id prefix
    try:
        prefix = f"goal-turn:{run}:%"
        rows = core.db.execute(
            "SELECT id, state, context FROM model_turns WHERE conversation=? AND state IN ('planned', 'generating') AND request_id LIKE ?",
            (chat, prefix),
        ).fetchall()
        for row in rows:
            t_id = row["id"]
            if t_id not in turns:
                try:
                    ctx = parse_object(row["context"], 16000)
                    if ctx.get("run_id") == run or ctx.get("goal_run", {}).get("run_id") == run:
                        turns.append(t_id)
                except Exception:
                    pass
    except Exception:
        pass

    return list(dict.fromkeys(turns))


def _canonical_db_identity(target):
    if target is None:
        return None
    if isinstance(target, CodingStore):
        if getattr(target, "_closed", False):
            raise RuntimeError("Database is closed")
        if hasattr(target, "db") and target.db:
            try:
                row = target.db.execute("PRAGMA database_list").fetchone()
                if row and row[2]:
                    return ("file", os.path.normcase(str(Path(row[2]).resolve())))
                elif row and not row[2]:
                    return ("memory", id(target))
            except Exception:
                pass
        p = str(getattr(target, "path", ""))
        if p == ":memory:" or not p:
            return ("memory", id(target))
        return ("file", os.path.normcase(str(Path(p).resolve())))

    # Manager (GoalRuns)
    if hasattr(target, "store") and target.store is not None:
        return _canonical_db_identity(target.store)

    if hasattr(target, "_store_for_thread"):
        try:
            thread_store = target._store_for_thread()
            if thread_store is not None:
                return _canonical_db_identity(thread_store)
        except Exception:
            pass

    if hasattr(target, "database"):
        db = target.database
        if isinstance(db, CodingStore):
            return _canonical_db_identity(db)
        if isinstance(db, (str, Path)):
            p = str(db)
            if p == ":memory:" or not p:
                return ("memory", id(db))
            return ("file", os.path.normcase(str(Path(p).resolve())))

    if hasattr(target, "store_factory") and callable(target.store_factory):
        try:
            temp_store = target.store_factory()
            try:
                return _canonical_db_identity(temp_store)
            finally:
                temp_store.close()
        except Exception:
            pass

    if isinstance(target, (str, Path)):
        p = str(target)
        if p == ":memory:" or not p:
            return ("memory", id(target))
        return ("file", os.path.normcase(str(Path(p).resolve())))

    return None


def _verify_persistence_authority(core, manager):
    if not isinstance(core, CodingStore):
        return

    core_ident = _canonical_db_identity(core)
    mgr_ident = _canonical_db_identity(manager)

    if core_ident is None or mgr_ident is None:
        raise ValueError("Cannot verify persistence authority: unresolvable database identity")

    core_kind, core_id = core_ident
    mgr_kind, mgr_id = mgr_ident

    if core_kind != mgr_kind:
        raise ValueError("Mismatched CodingStore persistence authority")

    if core_kind == "memory":
        if core_id != mgr_id:
            raise ValueError(
                "Incompatible in-memory store configuration: supervisor and manager must share the exact same CodingStore instance"
            )
    elif core_kind == "file":
        if core_id != mgr_id:
            raise ValueError("Mismatched CodingStore persistence authority")


class GoalSupervisor:
    def __init__(self, manager, owners, *, interval=2, batch=16, store=None, store_factory=None):
        owners = tuple(sorted(set(owners)))
        if not 1 <= len(owners) <= 32 or any(not isinstance(v, str) or not 1 <= len(v) <= 128 for v in owners):
            raise ValueError('Configured controller identities required')
        if type(batch) is not int or not 1 <= batch <= 32 or type(interval) not in {int, float} or not 0.1 <= interval <= 30:
            raise ValueError('Invalid supervisor bounds')
        self.manager = manager
        self.owners = owners
        self.interval = interval
        self.batch = batch
        self.cursor = 0
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        self.cycles = 0
        self.examined = 0
        self.recovered = 0
        self.unavailable = 0
        self.last_warning = None
        self._local = threading.local()

        # Resolve explicit store / factory / database
        self.store = store
        self.store_factory = store_factory
        if store is not None:
            self._store_thread_id = threading.get_ident()
        elif store_factory is not None:
            self.store = None
            self._store_thread_id = None
        elif getattr(manager, 'store', None) is not None:
            self.store = manager.store
            self._store_thread_id = getattr(manager, '_store_thread_id', threading.get_ident())
        elif isinstance(getattr(manager, 'database', None), CodingStore):
            self.store = manager.database
            self._store_thread_id = threading.get_ident()
        elif getattr(manager, 'store_factory', None) is not None:
            self.store_factory = manager.store_factory
            self._store_thread_id = None
        else:
            self._store_thread_id = None

        # Test-only CodingStore selection remains isolated: zero mutation of self.manager.
        # Zero runtime DDL: versioned persistence changes belong to migration lifecycle.

    @contextmanager
    def _core_scope(self):
        current_tid = threading.get_ident()

        # 1. Caller-owned store provided on the same thread:
        if self.store is not None and current_tid == self._store_thread_id:
            yield self.store
            return

        # 2. Store factory provided:
        if callable(self.store_factory):
            fresh_store = self.store_factory()
            if fresh_store is None:
                raise RuntimeError("Store factory returned None")
            if not hasattr(fresh_store, 'db') or not hasattr(fresh_store, 'clock'):
                raise TypeError("Store factory must return a CodingStore instance")
            if getattr(fresh_store, '_closed', False) or getattr(fresh_store, 'closed', False):
                raise RuntimeError("Store factory returned an already-closed store")
            fresh_tid = getattr(fresh_store, '_thread_id', None)
            if fresh_tid is not None and fresh_tid != current_tid:
                raise RuntimeError("Store factory returned a store owned by a different thread")
            try:
                yield fresh_store
            finally:
                if fresh_store is not self.store:
                    fresh_store.close()
            return

        # 3. File-backed persistent database path (connection recreation for worker threads):
        db_path = getattr(self.store, 'path', None) or (
            self.manager.database if isinstance(getattr(self.manager, 'database', None), (str, Path)) and str(self.manager.database) != ':memory:' else None
        )
        if self.store is not None and db_path and str(db_path) != ':memory:':
            fresh_store = CodingStore(str(db_path))
            try:
                yield fresh_store
            finally:
                fresh_store.close()
            return

        # 4. If CodingStore was configured or injected, NEVER cross-thread share or fallback to Core:
        if self.store is not None or self.store_factory is not None:
            store_path = str(getattr(self.store, 'path', ''))
            if store_path == ':memory:' or not store_path:
                raise RuntimeError("Caller-owned in-memory CodingStore cannot be shared across threads without store_factory")
            raise RuntimeError("CodingStore cannot be safely accessed across threads without a store_factory or persistent file-backed database")

        # 5. Legacy Jarvis Core fallback (only when no CodingStore was configured):
        if Core is None:
            raise RuntimeError("Jarvis Core is not available and no CodingStore was provided")
        with closing(Core(self.manager.database)) as core:
            yield core

    def tick(self):
        if self.stop.is_set() or not self.lock.acquire(blocking=False):
            return
        failed = False
        try:
            with self._core_scope() as core:
                _verify_persistence_authority(core, self.manager)

                if isinstance(core, CodingStore):
                    candidates_sql = _CODING_STORE_CANDIDATES_SQL
                    params = (self.cursor, json.dumps(self.owners), self.batch)
                else:
                    candidates_sql = _CANDIDATES_SQL
                    params = (self.cursor, json.dumps(self.owners), core.clock(), self.batch)

                rows = core.db.execute(candidates_sql, params).fetchall()
                if not rows:
                    self.cursor = 0
                for row in rows:
                    if self.stop.is_set():
                        break
                    self.cursor = row['id']
                    self.examined += 1
                    try:
                        saved = parse_object(row['content'], 16000)
                        run = saved.get('run_id')
                        if not isinstance(run, str) or not ID.fullmatch(run):
                            raise ValueError('Invalid canonical run')
                        if isinstance(core, CodingStore):
                            run_record = core.get_goal_run(row['owner'], run)
                            if not run_record or run_record.get('project') != row['project']:
                                raise ValueError('Missing or orphan coding_runs record')

                        deadline = saved.get('deadline')
                        if deadline is not None and core.clock() >= deadline:
                            # Preemptively interrupt in-flight model turns strictly and authoritatively
                            # belonging to this goal run before calling status(), so that the active_resource
                            # lock is never released while an execution turn is still in planned or generating state.
                            active_turns = _authoritative_goal_turns(
                                core, row['owner'], row['conversation'], run
                            )
                            interruption_succeeded = True
                            for at in active_turns:
                                try:
                                    turn_rec = core.model_turn(row['owner'], at)
                                    if turn_rec and turn_rec['state'] in {'planned', 'generating'}:
                                        core.interrupt_model_turn(row['owner'], at)
                                except Exception:
                                    try:
                                        turn_check = core.model_turn(row['owner'], at)
                                        if not turn_check or turn_check['state'] not in {'interrupted', 'completed'}:
                                            interruption_succeeded = False
                                            break
                                    except Exception:
                                        interruption_succeeded = False
                                        break

                                if hasattr(self.manager, 'dispatcher') and hasattr(self.manager.dispatcher, 'stop'):
                                    try:
                                        self.manager.dispatcher.stop(row['owner'], at)
                                    except TypeError:
                                        try:
                                            self.manager.dispatcher.stop(at)
                                        except CONFLICT_ERRORS:
                                            pass
                                        except Exception:
                                            interruption_succeeded = False
                                            break
                                    except CONFLICT_ERRORS:
                                        pass
                                    except Exception:
                                        interruption_succeeded = False
                                        break

                            if not interruption_succeeded:
                                # P0 Safety Invariant:
                                # If durable turn interruption or dispatcher stop failed, DO NOT invoke status()
                                # or transition to ready_for_review. Leave the goal in 'running' state in coding_runs.
                                # This keeps the active_resource lock held and allows the supervisor candidate query
                                # to retry interruption on subsequent supervisor ticks without hiding incomplete cleanup.
                                raise RuntimeError(
                                    f"Goal {run} active turn interruption or dispatcher stop incomplete; retrying on next tick"
                                )

                        status = self.manager.status(core, row['owner'], row['conversation'], run)
                        if status['state'] == 'ready_to_continue' and not self.stop.is_set():
                            result = self.manager.advance(
                                row['owner'],
                                row['conversation'],
                                run,
                                dispatch_allowed=lambda: not self.stop.is_set(),
                            )
                            if result['state'] == 'running':
                                self.recovered += 1
                        elif (
                            status['state'] == 'budget_limited'
                            and status.get('reason') == 'deadline'
                        ):
                            # Unattended expiration: status() has transitioned CodingStore
                            # run to ready_for_review and released the active_resource lock.
                            # Ensure any active planned/generating model turn is interrupted.
                            active_turn = status.get('turn_id')
                            if active_turn:
                                try:
                                    turn_data = core.model_turn(row['owner'], active_turn)
                                    if turn_data and turn_data['state'] in {'planned', 'generating'}:
                                        core.interrupt_model_turn(row['owner'], active_turn)
                                except Exception:
                                    pass
                                if hasattr(self.manager, 'dispatcher') and hasattr(self.manager.dispatcher, 'stop'):
                                    try:
                                        self.manager.dispatcher.stop(row['owner'], active_turn)
                                    except TypeError:
                                        try:
                                            self.manager.dispatcher.stop(active_turn)
                                        except Exception:
                                            pass
                                    except Exception:
                                        pass
                        elif (
                            status['state'] == 'waiting_change_review'
                            and status.get('failure_policy', {}).get('state') == 'enabled'
                            and len(status['verification']) == 1
                            and status['verification'][0]['state'] == 'failed'
                            and status['rounds_reserved'] < 3
                            and not self.stop.is_set()
                        ):
                            from .goal_failure_policy import GoalFailurePolicy

                            result = GoalFailurePolicy(self.manager).advance(
                                core,
                                row['owner'],
                                row['conversation'],
                                run,
                                dispatch_allowed=lambda: not self.stop.is_set(),
                            )
                            if result and result['state'] == 'running':
                                self.recovered += 1
                        elif (
                            status['state'] == 'waiting_change_review'
                            and status.get('verification_policy', {}).get('state') == 'enabled'
                            and len(status['verification']) == 1
                            and status['verification'][0]['state'] == 'not_requested'
                            and not self.stop.is_set()
                        ):
                            from .goal_verification_policy import GoalVerificationPolicy

                            GoalVerificationPolicy(self.manager).advance(
                                core,
                                row['owner'],
                                row['conversation'],
                                run,
                                dispatch_allowed=lambda: not self.stop.is_set(),
                            )
                    except Exception:
                        # Long-lived host boundary: retain canonical state and
                        # isolate unexpected adapter failures without raw data.
                        self.unavailable += 1
                        failed = True
            self.cycles += 1
        except ValueError as e:
            if (
                "Mismatched CodingStore persistence authority" in str(e)
                or "Incompatible in-memory" in str(e)
                or "Cannot verify persistence authority" in str(e)
            ):
                raise
            self.unavailable += 1
            failed = True
        except (OSError, sqlite3.Error):
            self.unavailable += 1
            failed = True
        finally:
            now = time.monotonic()
            if failed and (self.last_warning is None or now - self.last_warning >= 30):
                logging.getLogger(__name__).warning('Goal recovery unavailable; canonical work retained for review')
                self.last_warning = now
            self.lock.release()

    def start(self):
        if self.thread is not None or self.stop.is_set():
            raise ValueError('Supervisor already started or closed')

        def run():
            while not self.stop.is_set():
                self.tick()
                if self.stop.wait(self.interval):
                    break

        self.thread = threading.Thread(target=run, name='skyra-goal-supervisor', daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=10)

    def diagnostics(self):
        return {
            'cycles': self.cycles,
            'examined': self.examined,
            'recovered': self.recovered,
            'unavailable': self.unavailable,
            'closed': self.stop.is_set(),
            'draining': bool(self.thread and self.thread.is_alive() and self.stop.is_set()),
        }


def install_goal_supervisor(app, manager, credentials, *, store=None, store_factory=None):
    """Only host-configured controller identities participate; no renderer input."""
    from contextlib import asynccontextmanager

    owners = {c.actor for c in credentials if c.role == 'controller'}
    if not owners:
        return None
    supervisor = GoalSupervisor(manager, owners, store=store, store_factory=store_factory)
    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with previous(application) as state:
            supervisor.start()
            try:
                yield state
            finally:
                supervisor.close()

    app.router.lifespan_context = lifespan
    app.state.goal_supervisor = supervisor
    return supervisor
