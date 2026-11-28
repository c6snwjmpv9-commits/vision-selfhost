"""Extract text in a resource-limited, network-denied process or skip the file."""

import subprocess, sys
from pathlib import Path

LIMIT = 2_000_000


def extract(raw):
    if len(raw) > LIMIT or not raw.startswith(b"%PDF-"):
        return None
    script = str(Path(__file__).resolve())
    cmd = [sys.executable, "-I", script]
    if sys.platform == "darwin":
        # Paths only for interpreter, native libraries and this exact parser.
        import json

        roots = [
            sys.base_prefix,
            sys.prefix + "/lib",
            "/usr/lib",
            "/System/Library",
            "/Library/Apple/System/Library",
        ]
        profile = (
            "(version 1)(deny default)(allow process-exec)(allow sysctl-read)(allow mach-lookup)(allow file-read-metadata)(allow file-read* "
            + " ".join(
                "(subpath " + json.dumps(str(Path(r).resolve())) + ")" for r in roots
            )
            + " (literal "
            + json.dumps(script)
            + "))"
        )
        cmd = ["/usr/bin/sandbox-exec", "-p", profile, *cmd]
    elif sys.platform != "linux":
        return None
    try:
        res = subprocess.run(
            cmd,
            input=raw,
            capture_output=True,
            timeout=8,
            env={"LANG": "C.UTF-8"},
            cwd="/",
            close_fds=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (
        res.stdout.decode("utf-8", errors="replace")[:12000]
        if res.returncode == 0
        else None
    )


def main():
    import ctypes, ctypes.util, errno, io, resource
    from pypdf import PdfReader

    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2, 256 * 1024**2))
        # After imports allow only memory/IO on already open descriptors.
        sec = ctypes.CDLL("libseccomp.so.2")
        sec.seccomp_init.argtypes = [ctypes.c_uint32]
        sec.seccomp_init.restype = ctypes.c_void_p
        sec.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        sec.seccomp_rule_add.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        sec.seccomp_load.argtypes = [ctypes.c_void_p]
        ctx = sec.seccomp_init(0x00050000 | errno.EPERM)
        if not ctx:
            raise RuntimeError
        for name in "read write close fstat newfstatat lseek brk mmap mprotect munmap mremap madvise futex futex_time64 clock_gettime getrandom rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack getpid gettid exit exit_group".split():
            number = sec.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and sec.seccomp_rule_add(ctx, 0x7FFF0000, number, 0):
                raise RuntimeError
        if sec.seccomp_load(ctx):
            raise RuntimeError
    data = sys.stdin.buffer.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError
    reader = PdfReader(io.BytesIO(data), strict=True)
    if reader.is_encrypted or len(reader.pages) > 20:
        raise ValueError
    parts = []
    for page in reader.pages:
        parts.append((page.extract_text() or "")[:12000])
        if sum(map(len, parts)) >= 12000:
            break
    sys.stdout.buffer.write("\n".join(parts)[:12000].encode())


if __name__ == "__main__":
    main()
