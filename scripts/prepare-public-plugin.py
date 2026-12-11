#!/usr/bin/env python3
"""Build the public plugin draft and report missing submission prerequisites.

This checks the package, not OpenAI review eligibility, identity verification,
legal approval, domain verification, or live execution of review cases.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1] / 'plugins' / 'wonderframed'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--zip', type=Path, help='Write a draft ZIP even when submission prerequisites remain.')
args = parser.parse_args()
manifest = json.loads((root / 'plugin.json').read_text())
mcp = json.loads((root / 'mcp.json').read_text())
extension = manifest.get('extensions', {}).get('com.openai', {})
listing = extension.get('interface', {})
missing = []
for key, limit in {'displayName': 30, 'shortDescription': 30, 'longDescription': 4000, 'developerName': 80, 'category': 100}.items():
    value = listing.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        missing.append('Listing field: ' + key)
for key in ('websiteURL', 'supportURL', 'privacyPolicyURL', 'termsOfServiceURL'):
    value = listing.get(key, '')
    url = urlsplit(value)
    if url.scheme != 'https' or not url.hostname or url.username or url.password:
        missing.append('Public HTTPS URL: ' + key)
for key in ('composerIcon', 'logo'):
    value = listing.get(key, '')
    path = (root / value).resolve()
    if not value.startswith('./') or not path.is_relative_to(root.resolve()) or not path.is_file():
        missing.append('Packaged asset: ' + key)
review = extension.get('review', {})
for key, count in (('positive', 5), ('negative', 3)):
    cases = review.get('test_cases', {}).get(key, [])
    if len(cases) != count or any(not c.get('description') or not c.get('prompt') for c in cases):
        missing.append('Review cases: ' + key)
    if key == 'positive' and any(not c.get('tools_triggered') or not c.get('expected_behavior') for c in cases):
        missing.append('Positive review expected tools/results')
if not review.get('demo_recording_url', '').startswith('https://'):
    missing.append('Reviewer-accessible video walkthrough URL')
servers = mcp.get('mcpServers', {})
if len(servers) != 1:
    missing.append('Exactly one remote MCP server')
else:
    server = next(iter(servers.values()))
    auth = server.get('extensions', {}).get('com.openai', {}).get('auth', {})
    if server.get('type') != 'streamable-http' or auth.get('type') != 'oauth' or auth.get('client', {}).get('mode') != 'cimd':
        missing.append('Remote OAuth CIMD configuration')
print(json.dumps({'package': manifest['name'], 'version': manifest['version'], 'package_fields_complete': not missing,
    'missing_package_requirements': missing,
    'external_requirements': ['Verified publisher identity', 'Registry domain ownership verification',
        'Dedicated reviewer account and sample tablet, entered only in the secure dashboard',
        'Run all review cases using that test account and record results',
        'Complete policy attestations, obtain OpenAI review approval, then publish',
        'Confirm public listing works in an unrelated account before configuring the portal install link']}, indent=2))
if args.zip:
    args.zip.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(args.zip, 'w', ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob('*')):
            if path.is_file() and not any(part.startswith('.') for part in path.relative_to(root).parts):
                archive.write(path, path.relative_to(root))
    print('Draft ZIP: ' + str(args.zip))
if missing:
    raise SystemExit(1)
