"""Fail-closed resource ceilings for the private document worker."""
import os

_job=None

def apply_limits(*,memory_bytes=512*1024*1024,cpu_seconds=10):
    if type(memory_bytes) is not int or not 64*1024*1024<=memory_bytes<=2*1024*1024*1024 or type(cpu_seconds) is not int or not 1<=cpu_seconds<=60:raise ValueError('Invalid worker resource profile')
    global _job
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        class Basic(ctypes.Structure):
            _fields_=[('process_time',ctypes.c_int64),('job_time',ctypes.c_int64),
                ('flags',wintypes.DWORD),('min_working',ctypes.c_size_t),('max_working',ctypes.c_size_t),
                ('active',wintypes.DWORD),('affinity',ctypes.c_size_t),('priority',wintypes.DWORD),('scheduling',wintypes.DWORD)]
        class IO(ctypes.Structure):
            _fields_=[(name,ctypes.c_uint64) for name in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',IO),('process_memory',ctypes.c_size_t),
                ('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateJobObjectW.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR];kernel.CreateJobObjectW.restype=wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD];kernel.SetInformationJobObject.restype=wintypes.BOOL
        kernel.GetCurrentProcess.restype=wintypes.HANDLE
        kernel.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE];kernel.AssignProcessToJobObject.restype=wintypes.BOOL
        _job=kernel.CreateJobObjectW(None,None)
        limits=Extended();limits.basic.flags=0x100|0x200|0x2|0x2000;limits.job_memory=memory_bytes;limits.basic.process_time=cpu_seconds*10_000_000;limits.process_memory=memory_bytes
        if not _job or not kernel.SetInformationJobObject(_job,9,ctypes.byref(limits),ctypes.sizeof(limits)) or not kernel.AssignProcessToJobObject(_job,kernel.GetCurrentProcess()):
            raise RuntimeError('Worker resource limits unavailable')
    elif os.name=='posix':
        import resource
        resource.setrlimit(resource.RLIMIT_AS,(memory_bytes,memory_bytes))
        resource.setrlimit(resource.RLIMIT_CPU,(cpu_seconds,cpu_seconds))
    else:raise RuntimeError('Unsupported worker resource limits')
