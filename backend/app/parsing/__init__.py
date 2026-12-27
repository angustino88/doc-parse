"""Reads generated AUTOSAR BSW configuration (C, CSV, ARXML) without a compiler.

source      a file, cut into text and preprocessor directives
expression  constant expressions, for #if and for values
preprocess  follows #include and #if as a compiler does, but expands no macro in the data
initialiser { ... } lists with their comments
structs     names of the fields, from typedefs
tables      one table for each array, with names of rows and columns
links       from a value to the row that it means
objects     what all files together say about one event, one DTC, one CAN message
checks      what has to be true when everything was read correctly
"""
