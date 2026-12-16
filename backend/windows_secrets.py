import ctypes
import os
from ctypes import wintypes


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def protect(data, decrypt=False):
    """Windows DPAPI binds this record to the local Windows account."""
    if os.name != "nt":
        raise OSError("Use SMTP environment variables on this operating system.")
    dll = ctypes.windll.crypt32
    transform = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    buf = ctypes.create_string_buffer(data)
    source, target = Blob(len(data), ctypes.addressof(buf)), Blob()
    if not transform(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(target.data))
