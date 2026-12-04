"""Build an offline proposal preview from the committed notebook export."""
import hashlib
import json
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = ROOT / 'notebooks/outputs/check_records.json'
raw = source.read_bytes()
records = json.loads(raw)
assert records, 'Empty export'
seen = set()
for r in records:
    key = (r['trust_id'], r['reporting_period'], r['metric_name'])
    assert key not in seen, f'Duplicate check: {key}'
    seen.add(key)
    assert r['is_synthetic'] is False
    assert r['validation_status'] in ('reconciled', 'held')
    if r['computed_value'] is not None and r['reported_value'] is not None:
        assert Decimal(r['computed_value']) - Decimal(r['reported_value']) == Decimal(r['difference'])
    for url in r['evidence_references']:
        assert url.startswith('https://www.sec.gov/Archives/'), 'Unexpected evidence host'
# Embedding escapes prevents data from terminating the script element.
payload = json.dumps({'records': records, 'sha256': hashlib.sha256(raw).hexdigest()}, ensure_ascii=True).replace('<', '\\u003c')
template = (ROOT / 'mockup/proposal-demo.template.html').read_text()
(ROOT / 'mockup/proposal-demo.html').write_text(template.replace('__PAYLOAD__', payload))
print(f'Built proposal-demo.html from {len(records)} saved records')
