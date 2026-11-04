-- Execution consent belongs to the approved probe manifest, not the observation table.
-- Preserve the four-call pilot while allowing bounded future diagnostic batches.
ALTER TABLE skyra_code.model_probe_observations
    DROP CONSTRAINT model_probe_observations_probe_index_check;
ALTER TABLE skyra_code.model_probe_observations
    ADD CONSTRAINT model_probe_observations_probe_index_check CHECK (probe_index BETWEEN 0 AND 63);
