"""Publish recent South African vacancies from the public feed to WordPress."""
import csv
import hashlib
import html
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests

ENDPOINT = 'https://southafrica.mimusjobs.com/wp-json/wp/v2/job-listings'
HOSTS = {'www.myjobmag.co.za', 'jobs.smartrecruiters.com'}


def parse_date(value):
    value = re.sub(r'^(Posted|Deadline):\s*', '', value.strip(), flags=re.I)
    for fmt in ('%Y-%m-%d', '%b %d, %Y', '%B %d, %Y', '%d %B %Y', '%d/%m/%Y'):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def safe_url(value):
    try:
        parsed = urlsplit(value)
        return parsed.scheme == 'https' and parsed.netloc in HOSTS and len(parsed.path) > 1
    except ValueError:
        return False


def candidates(rows, today):
    ranked = []
    for row in rows:
        posted = parse_date(row['Date Posted'])
        deadline = parse_date(row['Deadline'])
        if not posted or not 0 <= (today - posted).days <= 30:
            continue
        if row['Deadline'].strip() and (not deadline or deadline < today):
            continue
        if not all(row[k].strip() for k in ('Job Title', 'Job Description', 'Job Location')):
            continue
        if not all(safe_url(row[k]) for k in ('Job URL', 'Application')):
            continue
        ranked.append((posted, row, deadline))
    return sorted(ranked, key=lambda item: item[0], reverse=True)


def payload(row, deadline):
    source = row['Job URL']
    title = row['Job Title'].strip()
    suffix = hashlib.sha256(source.encode()).hexdigest()[:16]
    stem = re.sub('[^a-z0-9]+', '-', title.lower()).strip('-')[:60] or 'job'
    parts = ['<p>' + html.escape(row['Job Description']) + '</p>']
    for key in ('Job Qualifications', 'Job Experience'):
        if row[key].strip():
            parts.append('<p><strong>' + key + '</strong><br>' + html.escape(row[key]) + '</p>')
    parts.append('<p><a href="' + html.escape(row['Application'], quote=True) + '">View original vacancy and apply</a></p>')
    content = '\n'.join(parts)
    meta = {'_job_title': title, '_job_location': row['Job Location'],
            '_company_name': row['Company Name'], '_application': row['Application'],
            '_job_source_url': source, '_job_description': content,
            '_job_type': row['Job Type'], '_job_field': row['Job Field']}
    if deadline:
        meta['_job_expires'] = deadline.isoformat()
    return {'slug': stem + '-' + suffix, 'title': title, 'content': content,
            'status': 'publish', 'meta': meta}


def publish(session, data):
    source = data['meta']['_job_source_url']
    for params in ({'slug': data['slug']}, {'search': data['title'], 'per_page': 30}):
        response = session.get(ENDPOINT, params=params, timeout=25, allow_redirects=False)
        if response.status_code != 200 or not isinstance(response.json(), list):
            raise RuntimeError(f'WordPress lookup failed (HTTP {response.status_code})')
        for post in response.json():
            meta = post.get('meta') or {}
            if post['slug'] == data['slug'] or (isinstance(meta, dict) and meta.get('_job_source_url') == source):
                return False
    response = session.post(ENDPOINT, json=data, timeout=45, allow_redirects=False)
    if response.status_code != 201:
        raise RuntimeError(f'WordPress creation failed (HTTP {response.status_code})')
    post = response.json()
    if not post.get('id') or post.get('status') != 'publish':
        raise RuntimeError('WordPress did not confirm publication')
    print('Published WordPress ID', post['id'], flush=True)
    return True


def main():
    today = datetime.now(timezone(timedelta(hours=2))).date()
    with open('posted_jobs.csv', encoding='utf-8-sig', newline='') as feed:
        jobs = candidates(csv.DictReader(feed), today)
    print('Eligible recent South African vacancies:', len(jobs), flush=True)
    user = os.getenv('WP_USERNAME', '').strip()
    password = os.getenv('WP_APP_PASSWORD', '').strip()
    if not user or not password:
        raise SystemExit('CSV saved. Configure WP_USERNAME and WP_APP_PASSWORD in GitHub Actions secrets.')
    if not jobs:
        raise SystemExit('No current vacancies with verified source links in the feed')
    with requests.Session() as session:
        session.auth = (user, password)
        if os.getenv('INTERNAL_BOT_KEY'):
            session.headers['X-Internal-Auth'] = os.environ['INTERNAL_BOT_KEY']
        created = existing = 0
        for _, row, deadline in jobs:
            if publish(session, payload(row, deadline)):
                created += 1
            else:
                existing += 1
            if created >= 40:
                break
        print(f'WordPress published={created} existing={existing}')


if __name__ == '__main__':
    main()
