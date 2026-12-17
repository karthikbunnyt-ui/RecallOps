"""Live smoke test: save a synthetic probe and recall that exact document."""
import time
from uuid import uuid4
from memory import remember_incident, recall_evidence


def main():
    probe_id = 'SETUP-' + uuid4().hex[:12]
    print('Saving one synthetic test incident to Hindsight...', flush=True)
    remember_incident({
        'incident_id': probe_id, 'kind': 'setup_probe',
        'service': 'setup-payments-api', 'environment': 'Synthetic test',
        'title': f'Database connection pool exhausted ({probe_id})',
        'description': 'Synthetic payments failed with 503 during a test traffic spike.',
        'logs': 'connection pool exhausted (timeout after 30s)',
        'root_cause': 'Test connection pool of 10 was too small',
        'worked': 'Increased test pool from 10 to 50', 'outcome': 'Resolved',
    })
    print('Ingestion completed. Verifying the same document can be recalled...', flush=True)
    for attempt in range(4):
        found = recall_evidence(f'{probe_id} setup-payments-api database pool cause and fix',
                                limit=20, kind='setup_probe')
        if any(item['document_id'] == probe_id for item in found):
            print(f'RECALL WORKS! Verified document {probe_id}.')
            return 0
        if attempt < 3:
            time.sleep(2)
    print('FAIL: saved the probe but could not retrieve that exact document.')
    return 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f'MEMORY TEST FAILED ({type(error).__name__}). Check Hindsight settings and connectivity.')
        raise SystemExit(1)
