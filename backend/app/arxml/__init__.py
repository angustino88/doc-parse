"""Edits the ECUC values in ARXML files, from which a build tool then generates the code.

    document.py   one file: where each container and each value is, and changes that leave all
                  other bytes as they are
    draft.py      what was changed here and is not on the PC yet, with the steps to take back
    edits.py      changes over all files: set, copy, rename, delete, new
    rows.py       the containers as tables, and what is different between two files
    sheet.py      the tables as Excel or CSV, and back
    network.py    the messages and signals of a DBC or KCD file, for Com, PduR, CanIf and EcuC
    faults.py     a list of events with their DTCs and functions, for Dem and FiM
    attributes.py which attributes an event and a DTC can have, and where
    dem.py        all attributes that AUTOSAR has for them
    lists.py      a list of NvM blocks, DIDs or routines, with all that belongs to each
    forms.py      these lists with plain words, as somebody in a project fills them in
    workbook.py   the forms as an Excel file, with a guide and a sheet for each
    standard.py   all containers and attributes that AUTOSAR has for Dcm and NvM, from standard/
    compare.py    if two containers or values are the same
    ids.py        numbers that may be there only once
    api.py        the addresses for the page

The definitions of the parameters are not read. What a container can have is learned from the
others of the same kind. So a parameter that is nowhere in the files cannot be added here. Only
for events and DTCs (dem.py) and for Dcm and NvM (standard.py), those of AUTOSAR are known too.
"""
