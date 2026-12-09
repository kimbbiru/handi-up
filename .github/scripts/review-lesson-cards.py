"""One-off audit of the existing lesson catalogue. Output only public card metadata."""
import json
import os
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
import collect as c
import collection_updates as cu
import history_thumbnails as ht
import lesson_history as lh
import youtube_history_api as yt

PAIR = ('7evcPdbJYIU', 'pNfu6WjYCTw')
FILES = ('history.js', 'archive.js')
FIELDS = ('shots', 'topics', 'tagReview', 'thumbnailEvidence', 'thumbnailReviewed',
          'thumbnailRetried', 'thumbnailEvidenceChecked', 'thumbnailAttempt')

def read(file):
    return cu.js_value(Path(file).read_text('utf8'))

def rows(file, data):
    return data['lessons'] if file == 'archive.js' else data

def save_js(file, data):
    prefix = c.PREFIX if file == 'archive.js' else lh.PREFIX
    lh.atomic(Path(file), prefix.encode() + lh.packed(data) + b';\n')

def metrics():
    response = yt.get(os.environ['YOUTUBE_API_KEY'], 'videos', part='contentDetails,statistics,status',
                      id=','.join(PAIR))
    checked = datetime.now(c.KST).date().isoformat()
    result = {}
    for item in response['items']:
        vid = item['id']
        assert vid in PAIR
        count = item.get('statistics', {}).get('viewCount')
        result[vid] = {'seconds': yt.duration(item['contentDetails']['duration']),
                       'views': int(count) if count is not None else None}
    Path('metrics.json').write_bytes(lh.packed({'checked': checked, 'items': result}))
    print('Official video metadata', checked, result, flush=True)

def review(shard, shards):
    work = []
    for file in FILES:
        for row in rows(file, read(file)):
            if row.get('tagReview') == 'manual' or not ht.review_url(row):
                continue
            if not row.get('thumbnailReviewed') or ht.second_pass(row) or ht.needs_evidence(row):
                work.append((file, row))
    work = work[shard::shards]
    now = datetime.now(c.KST).isoformat(timespec='seconds')
    def check(entry):
        file, row = entry
        url = ht.review_url(row)
        if not re.fullmatch(r'https://i\.ytimg\.com/vi(?:_webp)?/[\w-]{11}/[^/?#]+(?:\?[^#]*)?', url):
            return None
        if url.split('/')[4] != row['id']:
            return None
        initial = {key: row[key] for key in FIELDS if key in row}
        c.supplement_title_shots(row)
        if not ht.inspect(row):
            return None
        if ht.second_pass(row):
            ht.inspect(row)
        row['thumbnailAttempt'] = now
        return {'file': file, 'id': row['id'], 'title': row['title'], 'url': url, 'before': initial,
                'after': {key: row[key] for key in FIELDS if key in row}}
    results = []
    failed = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (file, row), item in zip(work, pool.map(check, work)):
            if item:
                results.append(item)
            else:
                failed.append([file, row['id']])
            done = len(results) + len(failed)
            if done % 500 == 0: print('checked', done, '/', len(work), flush=True)
    Path(f'review-{shard}.json').write_bytes(lh.packed({'results': results, 'failed': failed}))
    print('Processed', len(work), 'read', len(results), 'unreadable', len(failed), flush=True)

def merge(directory):
    source = Path(directory)
    data = {f: read(f) for f in FILES}
    lookup = {f: {r['id']: r for r in rows(f, val)} for f, val in data.items()}
    counts = Counter()
    examples = []
    for file in sorted(source.glob('review-*.json')):
        batch = json.loads(file.read_bytes())
        counts['unreadable'] += len(batch['failed'])
        for change in batch['results']:
            row = lookup[change['file']].get(change['id'])
            before, after = change['before'], change['after']
            if (row is None or row['title'] != change['title'] or ht.review_url(row) != change['url']
                or {k: row[k] for k in FIELDS if k in row} != before):
                counts['concurrent_changes_preserved'] += 1
                continue
            new_tags = (set(after['shots'] + after['topics']) - set(before.get('shots', []) + before.get('topics', [])))
            if new_tags:
                counts['enriched'] += 1
                if len(examples) < 20:
                    examples.append((row['id'], row['title'], sorted(new_tags)))
            row.update(after)
            counts['reviewed'] += 1
    stats = json.loads((source / 'metrics.json').read_bytes())
    for vid in PAIR:
        row = lookup['history.js'][vid]
        # A later successful source check takes precedence over this batch.
        if max(row.get('viewsChecked',''), row.get('apiStatsAttempt',''))[:10] > stats['checked']:
            continue
        item = stats['items'].get(vid, {})
        if item.get('seconds'): row['seconds'] = item['seconds']
        row['apiStatsAttempt'] = stats['checked']
        if item.get('views') is not None:
            row.update(views=item['views'], viewsChecked=stats['checked'])
            row.pop('metricsStatus', None)
            row.pop('viewsStatus', None)
        else:
            row['metricsStatus'] = 'missingFields' if item else 'noResult'
            if row.get('views') is not None: row['viewsStatus'] = 'previous'
    for f in FILES: save_js(f, data[f])
    report = cu.load_report()
    hist = rows('history.js', data['history.js'])
    reviewable = [r for r in hist if r.get('tagReview') != 'manual' and ht.review_url(r)]
    report['thumbnailReview'] = {'total': len(reviewable), 'evidence': sum(bool(r.get('thumbnailEvidence')) for r in reviewable),
        'legacyPending': sum(bool(ht.needs_evidence(r)) for r in reviewable),
        'reviewed': sum(bool(r.get('thumbnailReviewed')) for r in reviewable), 'retry': sum(bool(ht.second_pass(r)) for r in reviewable)}
    cu.save(report)
    print('Card audit', dict(counts), 'coverage', report['thumbnailReview'], 'examples', json.dumps(examples, ensure_ascii=False),flush=True)

if __name__ == '__main__':
    if sys.argv[1] == 'metrics': metrics()
    elif sys.argv[1] == 'review': review(int(sys.argv[2]), int(sys.argv[3]))
    else: merge(sys.argv[2])
