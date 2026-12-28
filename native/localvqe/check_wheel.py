"""Check that the library in an installed wheel loads, finds its CPU backend and has the functions that SIC uses."""

import ctypes

from sic_localvqe_native import library_path

library = ctypes.CDLL(library_path())
library.localvqe_list_devices()
library.localvqe_options_new.restype = ctypes.c_size_t
assert library.localvqe_options_new() != 0
print("Loaded", library_path())
