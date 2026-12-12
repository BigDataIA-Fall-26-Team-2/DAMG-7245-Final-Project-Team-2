"""Strict, independent check: does a stored loan-month Parquet hold exactly what the lender filed in the XML?

Written separately from parse.py on purpose: it imports nothing from it, reads the XML with its own expat-based
reader, and learns how each column is stored from the Parquet file's own schema. A check that reuses the
converter's reading code repeats the converter's mistakes; the old gold.py did, and missed 13,592 lost values.

Rules (zero tolerance; any difference makes the month FAIL):
  1. Same number of loans, in the same order: Parquet row i is the i-th <assets> of the XML.
  2. Every tag in the XML has a column, and the file has no tags outside a loan, nested tags or attributes.
  3. Numbers: the XML digits and the stored value are equal as exact decimals (33865.00000000 = 33865).
     Spaces around a number are not part of it ("538 " = 538).
  4. Text: identical, character for character.
  5. A tag repeated inside one loan: every value kept, in filed order (a list column).
  6. A word in a number column (credit score "NONE"): the number is empty and the word is kept in <column>_text.
  7. A tag missing from a loan, or written empty: the stored value is empty.
  8. Constant columns (cik, seq, loan_accession) hold the expected value on every row.
  9. The total of every number column is the same (exact sum of the XML digits vs Arrow's sum of the column).
Problems in the lender's file that are not conversion errors (the same loan ID twice, a loan without an ID or
reporting period) are reported as warnings and do not fail the month.
"""
import collections
import re
import time
from decimal import Decimal
from xml.parsers import expat

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

DIGITS = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
REQUIRED = ("assetNumber", "reportingPeriodBeginningDate", "reportingPeriodEndingDate")
MAX_EXAMPLES = 25
CHUNK = 1 << 20


def _xml_loans(source, problems):
    """Yield each loan as a list of (tag, text) in filed order. source: path or binary file object."""
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    state = {"depth": 0, "loan": None, "text": None}
    ready = []

    def local(name):
        return name.rsplit("}", 1)[-1]

    def start(name, attrs):
        state["depth"] += 1
        d = state["depth"]
        if d == 2:
            if local(name) != "assets":
                problems.append(f"<{local(name)}> directly under the root (expected <assets>)")
            state["loan"] = []
        elif d == 3:
            if attrs:
                problems.append(f"<{local(name)}> has attributes {attrs}")
            state["text"] = []
        elif d > 3:
            problems.append(f"<{local(name)}> nested inside a field")

    def end(name):
        d = state["depth"]
        if d == 3:
            state["loan"].append((local(name), "".join(state["text"])))
            state["text"] = None
        elif d == 2:
            ready.append(state["loan"])
            state["loan"] = None
        state["depth"] -= 1

    def chars(data):
        if state["text"] is not None and state["depth"] == 3:
            state["text"].append(data)

    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, chars
    f = source if hasattr(source, "read") else open(source, "rb")
    try:
        while True:
            chunk = f.read(CHUNK)
            parser.Parse(chunk, not chunk)
            yield from ready
            ready.clear()
            if not chunk:
                break
    finally:
        if f is not source:
            f.close()


def _kinds(schema):
    kinds = {}
    for field in schema:
        t = field.type
        if pa.types.is_list(t):
            kinds[field.name] = "list"
        elif pa.types.is_decimal(t) or pa.types.is_integer(t):
            kinds[field.name] = "number"
        elif pa.types.is_floating(t):
            kinds[field.name] = "float"          # approximate: can never prove exactness, always a failure
        else:
            kinds[field.name] = "text"
    return kinds


def _parquet_rows(pf):
    for batch in pf.iter_batches(batch_size=20_000):
        cols = {name: batch.column(i).to_pylist() for i, name in enumerate(batch.schema.names)}
        names = list(cols)
        for j in range(batch.num_rows):
            yield {n: cols[n][j] for n in names}


def check(xml_source, parquet_path, constants=None):
    """Compare one XML file with its Parquet. Returns a JSON-ready report; report['status'] is 'PASS' or 'FAIL'."""
    t0 = time.time()
    constants = dict(constants or {})
    pf = pq.ParquetFile(parquet_path)
    kinds = _kinds(pf.schema_arrow)
    words = {c[:-5] for c in kinds if c.endswith("_text") and kinds.get(c[:-5]) == "number"}
    data_cols = [c for c in kinds if c not in constants and not (c.endswith("_text") and c[:-5] in words)]

    bad = collections.Counter()
    examples = []
    counts = collections.Counter()
    xml_sum = collections.defaultdict(Decimal)
    ids = collections.Counter()
    missing_required = collections.Counter()
    structure = []

    def miss(row, loan_id, col, problem, xml_value, stored):
        bad[(col, problem)] += 1
        if len(examples) < MAX_EXAMPLES:
            examples.append({"row": row, "assetNumber": loan_id, "column": col, "problem": problem,
                             "xml": xml_value, "parquet": None if stored is None else str(stored)})

    rows = _parquet_rows(pf)
    n_xml = n_pq = 0
    for loan in _xml_loans(xml_source, structure):
        stored = next(rows, None)
        n_xml += 1
        values = collections.defaultdict(list)
        for tag, text in loan:
            values[tag].append(text)
        loan_id = values.get("assetNumber", [None])[0]
        ids[loan_id] += 1
        for r in REQUIRED:
            if not values.get(r) or not values[r][0]:
                missing_required[r] += 1
        if stored is None:
            continue
        n_pq += 1
        row = n_xml - 1
        for col, expected in constants.items():
            if stored.get(col) != expected:
                miss(row, loan_id, col, "constant column wrong", expected, stored.get(col))
        for tag, texts in values.items():
            kind = kinds.get(tag)
            got = stored.get(tag)
            if kind is None:
                miss(row, loan_id, tag, "tag has no column", texts, None)
                continue
            if kind == "list":
                counts["list values"] += len(texts)
                if got != [t if t != "" else None for t in texts]:
                    miss(row, loan_id, tag, "list differs", texts, got)
                continue
            if len(texts) > 1:
                miss(row, loan_id, tag, "tag repeated but column holds one value", texts, got)
                continue
            text = texts[0]
            if kind == "text":
                counts["text values"] += 1
                if got != (text if text != "" else None):
                    miss(row, loan_id, tag, "text differs", text, got)
            elif kind == "float":
                miss(row, loan_id, tag, "stored as approximate float", text, got)
            else:
                word = stored.get(tag + "_text") if tag in words else None
                s = text.strip()
                if s == "":
                    if got is not None or word is not None:
                        miss(row, loan_id, tag, "empty in XML but value stored", text, got if got is not None else word)
                elif DIGITS.fullmatch(s):
                    counts["number values"] += 1
                    xml_sum[tag] += Decimal(s)
                    if got is None or Decimal(got) != Decimal(s) or word is not None:
                        miss(row, loan_id, tag, "number differs", text, got)
                else:
                    counts["words in number fields"] += 1
                    if tag not in words:
                        miss(row, loan_id, tag, "word in number field has no _text column", text, got)
                    elif got is not None or word != text:
                        miss(row, loan_id, tag, "word not kept", text, word)
        for col in data_cols:
            if col not in values and stored.get(col) is not None:
                miss(row, loan_id, col, "absent in XML but value stored", None, stored.get(col))
        for w in words:
            if w not in values and stored.get(w + "_text") is not None:
                miss(row, loan_id, w + "_text", "absent in XML but word stored", None, stored.get(w + "_text"))
    extra = sum(1 for _ in rows)
    n_pq += extra

    for p in structure[:MAX_EXAMPLES]:
        bad[("structure", p)] += 1
    if len(structure) > MAX_EXAMPLES:
        bad[("structure", "more structure problems")] += len(structure) - MAX_EXAMPLES
    if n_xml != n_pq:
        bad[("rows", f"XML has {n_xml} loans, Parquet has {n_pq} rows")] += 1

    totals = {}
    table = pq.read_table(parquet_path, columns=[c for c in data_cols if kinds[c] == "number"])
    for col in table.column_names:
        pq_total = pc.sum(table[col]).as_py()
        pq_total = Decimal(0) if pq_total is None else Decimal(pq_total)
        totals[col] = {"xml": str(xml_sum.get(col, Decimal(0))), "parquet": str(pq_total)}
        if xml_sum.get(col, Decimal(0)) != pq_total:
            bad[(col, "column total differs")] += 1

    dup = {k: v for k, v in ids.items() if v > 1 and k is not None}
    report = {
        "status": "PASS" if not bad else "FAIL",
        "xml_loans": n_xml, "parquet_rows": n_pq, "values_compared": dict(counts),
        "differences": sum(bad.values()),
        "differences_by_column": {f"{c}: {p}": n for (c, p), n in bad.most_common()},
        "examples": examples,
        "warnings": {"duplicate_loan_ids": len(dup), "duplicate_examples": list(dup)[:5],
                     "loans_missing_required": dict(missing_required)},
        "totals": totals,
        "seconds": round(time.time() - t0, 1),
    }
    return report
