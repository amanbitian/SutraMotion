"""Verify a pinned ROCm device using a small GPU memory operation."""
from __future__ import annotations

import ctypes as c
import json


def probe() -> dict:
    hip = c.CDLL("libamdhip64.so")
    hip.hipGetErrorString.restype = c.c_char_p
    hip.hipMalloc.argtypes = (c.POINTER(c.c_void_p), c.c_size_t)
    hip.hipMemset.argtypes = (c.c_void_p, c.c_int, c.c_size_t)
    hip.hipMemcpy.argtypes = (c.c_void_p, c.c_void_p, c.c_size_t, c.c_int)
    hip.hipMemGetInfo.argtypes = (c.POINTER(c.c_size_t), c.POINTER(c.c_size_t))

    def check(function: str, *args) -> None:
        result = getattr(hip, function)(*args)
        if result:
            info = hip.hipGetErrorString(result)
            raise RuntimeError(f"{function}: {info.decode() if info else result}")

    check("hipInit", 0)
    count = c.c_int()
    check("hipGetDeviceCount", c.byref(count))
    if count.value != 1:
        raise RuntimeError(f"calibration expected one visible device, found {count.value}")
    check("hipSetDevice", 0)
    bus, name = c.create_string_buffer(32), c.create_string_buffer(256)
    check("hipDeviceGetPCIBusId", bus, len(bus), 0)
    check("hipDeviceGetName", name, len(name), 0)
    free, total = c.c_size_t(), c.c_size_t()
    check("hipMemGetInfo", c.byref(free), c.byref(total))
    size = 65536
    memory = c.c_void_p()
    check("hipMalloc", c.byref(memory), size)
    try:
        check("hipMemset", memory, 0x5A, size)
        check("hipDeviceSynchronize")
        output = c.create_string_buffer(size)
        check("hipMemcpy", output, memory, size, 2)  # hipMemcpyDeviceToHost
        if output.raw != b"Z" * size:
            raise RuntimeError("GPU memory operation did not return the expected bytes")
    finally:
        check("hipFree", memory)
    return {"name": name.value.decode(), "bus": bus.value.decode(),
            "memory_mb": total.value // 1024**2, "checked_bytes": size}


if __name__ == "__main__":
    print(json.dumps(probe()))
