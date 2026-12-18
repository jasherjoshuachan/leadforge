"""Socrata open-data downloads (data.oregon.gov, data.ct.gov): one CSV query with a row limit, refused when the limit is reached
(the file may be cut)."""
import os
import urllib.parse

from . import _files

SUFFIXES = {"JR", "SR", "II", "III", "IV"}


def download(url, dest, where, limit, order):
    query = urllib.parse.urlencode({"$where": where, "$limit": limit, "$order": order})
    new = dest + ".new"                            # checked before it replaces the file in use: a bad copy never looks fresh
    try:
        _files.fetch(f"{url}?{query}", new, text=True)
        n = sum(1 for _ in _files.rows(new, encoding="utf-8"))
        if n >= limit:
            raise _files.DownloadError(f"{url}: {n} rows reached the limit {limit}, the file may be cut")
        if n == 0:
            raise _files.DownloadError(f"{url}: no rows (the dataset or its columns may have changed)")
        os.replace(new, dest)
    finally:
        if os.path.exists(new):
            os.remove(new)
    return dest


def person(name):
    """'JANE A ROE JR' -> 'Jane A Roe Jr'; 'ROE, JANE A' -> 'Jane A Roe'; 'ROE, JOHN JR' -> 'John Roe Jr'."""
    name = " ".join((name or "").split())
    if "," in name:
        last, _, first = name.partition(",")
        given = first.split()
        tail = [w for w in given if w.upper().strip(".") in SUFFIXES]    # 'ROE, JOHN JR' -> 'John Roe Jr', not 'John Jr Roe'
        name = " ".join([w for w in given if w not in tail] + [last.strip()] + tail)
    return name.title()
