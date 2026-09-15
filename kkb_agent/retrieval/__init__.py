"""Catalog search: one embedding per series and per gold column, searched by meaning.

documents.py  what text is embedded for each catalog object
index.py      build and load the vector store (data/index/, outside DuckLake)
search.py     question -> ranked series and gold columns
"""
