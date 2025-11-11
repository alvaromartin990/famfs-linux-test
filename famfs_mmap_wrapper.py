#!/usr/bin/env python3
"""
Python wrapper for FamFS mmap helper library

This provides a Pythonic interface to the C mmap helper library
for efficient memory-mapped operations on FamFS files.

Usage:
    from famfs_mmap_wrapper import FamFSFile

    # Write
    with FamFSFile("/mnt/famfs/myfile.dat", writable=True) as f:
        f.write(b"Hello FamFS!", offset=0)
        f.flush()

    # Read
    with FamFSFile("/mnt/famfs/myfile.dat") as f:
        data = f.read(size=100, offset=0)
"""

import ctypes
import os
from typing import Optional


class FamFSMmapHandle(ctypes.Structure):
    """C structure for mmap handle"""
    _fields_ = [
        ("fd", ctypes.c_int),
        ("addr", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
        ("writable", ctypes.c_int),
    ]


class FamFSFile:
    """
    Context manager for memory-mapped FamFS files.

    This provides efficient direct memory access to FamFS files,
    which map to shared CXL memory.
    """

    def __init__(self, filepath: str, writable: bool = False, lib_path: Optional[str] = None):
        """
        Initialize FamFS file handle.

        Args:
            filepath: Path to FamFS file
            writable: Open for writing (default: read-only)
            lib_path: Path to libfamfs_mmap.so (auto-detected if None)
        """
        self.filepath = filepath
        self.writable = writable
        self.handle = FamFSMmapHandle()
        self._lib = None
        self._opened = False

        # Load shared library
        if lib_path is None:
            # Try to find library in common locations
            search_paths = [
                "./libfamfs_mmap.so",
                "/usr/local/lib/libfamfs_mmap.so",
                "/usr/lib/libfamfs_mmap.so",
                os.path.join(os.path.dirname(__file__), "libfamfs_mmap.so"),
            ]
            for path in search_paths:
                if os.path.exists(path):
                    lib_path = path
                    break

        if lib_path is None:
            raise RuntimeError(
                "Could not find libfamfs_mmap.so. "
                "Please compile famfs_mmap_helper.c first:\n"
                "  gcc -shared -fPIC -o libfamfs_mmap.so famfs_mmap_helper.c"
            )

        try:
            self._lib = ctypes.CDLL(lib_path)
        except OSError as e:
            raise RuntimeError(f"Failed to load {lib_path}: {e}")

        # Set up function signatures
        self._setup_library()

    def _setup_library(self):
        """Set up ctypes function signatures"""
        # famfs_mmap_open
        self._lib.famfs_mmap_open.argtypes = [
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.POINTER(FamFSMmapHandle)
        ]
        self._lib.famfs_mmap_open.restype = ctypes.c_int

        # famfs_mmap_close
        self._lib.famfs_mmap_close.argtypes = [ctypes.POINTER(FamFSMmapHandle)]
        self._lib.famfs_mmap_close.restype = ctypes.c_int

        # famfs_mmap_read
        self._lib.famfs_mmap_read.argtypes = [
            ctypes.POINTER(FamFSMmapHandle),
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t
        ]
        self._lib.famfs_mmap_read.restype = ctypes.c_ssize_t

        # famfs_mmap_write
        self._lib.famfs_mmap_write.argtypes = [
            ctypes.POINTER(FamFSMmapHandle),
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t
        ]
        self._lib.famfs_mmap_write.restype = ctypes.c_ssize_t

        # famfs_cache_flush
        self._lib.famfs_cache_flush.argtypes = [
            ctypes.POINTER(FamFSMmapHandle),
            ctypes.c_size_t,
            ctypes.c_size_t
        ]
        self._lib.famfs_cache_flush.restype = ctypes.c_int

    def open(self):
        """Open the file for memory-mapped access"""
        if self._opened:
            return

        ret = self._lib.famfs_mmap_open(
            self.filepath.encode('utf-8'),
            1 if self.writable else 0,
            ctypes.byref(self.handle)
        )

        if ret < 0:
            raise IOError(f"Failed to open {self.filepath}")

        self._opened = True

    def close(self):
        """Close the memory-mapped file"""
        if not self._opened:
            return

        ret = self._lib.famfs_mmap_close(ctypes.byref(self.handle))
        if ret < 0:
            raise IOError(f"Failed to close {self.filepath}")

        self._opened = False

    def read(self, size: int = -1, offset: int = 0) -> bytes:
        """
        Read data from the file.

        Args:
            size: Number of bytes to read (-1 for entire file)
            offset: Offset to start reading from

        Returns:
            Data read from file
        """
        if not self._opened:
            raise RuntimeError("File not opened")

        if size == -1:
            size = self.handle.size - offset

        buffer = ctypes.create_string_buffer(size)
        ret = self._lib.famfs_mmap_read(
            ctypes.byref(self.handle),
            offset,
            buffer,
            size
        )

        if ret < 0:
            raise IOError(f"Failed to read from {self.filepath}")

        return buffer.raw[:ret]

    def write(self, data: bytes, offset: int = 0) -> int:
        """
        Write data to the file.

        Args:
            data: Data to write
            offset: Offset to start writing at

        Returns:
            Number of bytes written
        """
        if not self._opened:
            raise RuntimeError("File not opened")

        if not self.writable:
            raise RuntimeError("File not opened for writing")

        ret = self._lib.famfs_mmap_write(
            ctypes.byref(self.handle),
            offset,
            data,
            len(data)
        )

        if ret < 0:
            raise IOError(f"Failed to write to {self.filepath}")

        return ret

    def flush(self, offset: int = 0, size: int = -1):
        """
        Flush processor cache for a region.

        Args:
            offset: Offset to start flushing
            size: Number of bytes to flush (-1 for entire file)
        """
        if not self._opened:
            raise RuntimeError("File not opened")

        if size == -1:
            size = self.handle.size - offset

        ret = self._lib.famfs_cache_flush(
            ctypes.byref(self.handle),
            offset,
            size
        )

        if ret < 0:
            raise IOError(f"Failed to flush cache for {self.filepath}")

    @property
    def size(self) -> int:
        """Get file size"""
        if not self._opened:
            raise RuntimeError("File not opened")
        return self.handle.size

    def __enter__(self):
        """Context manager entry"""
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit"""
        self.close()
        return False


# Example usage
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <famfs_file_path>")
        sys.exit(1)

    filepath = sys.argv[1]

    print("=== FamFS Python Wrapper Test ===\n")

    # Write test
    print(f"Opening {filepath} for writing...")
    with FamFSFile(filepath, writable=True) as f:
        test_data = b"Hello from Python FamFS wrapper! " * 10
        print(f"Writing {len(test_data)} bytes...")
        f.write(test_data, offset=0)
        f.flush()
        print("Write complete.\n")

    # Read test
    print(f"Opening {filepath} for reading...")
    with FamFSFile(filepath, writable=False) as f:
        print(f"File size: {f.size} bytes")
        data = f.read(size=200, offset=0)
        print(f"Read {len(data)} bytes:")
        print(data.decode('utf-8', errors='ignore'))
        print("\n✓ Test complete!")
