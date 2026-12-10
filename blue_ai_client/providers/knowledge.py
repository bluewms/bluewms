"""Read native Tencent Wiki tools using the current business user's identity."""
import hashlib
import json
import time
from urllib.parse import urlsplit, urlunsplit

import requests

from odoo.exceptions import UserError

from ..guard import REQUIRED_GUIDANCE

MAX_RESPONSE = 262144
MAX_PAGES = 12
MAX_TOTAL = 196608


class NativeWiki:
    def __init__(self, client, hook_code, contract='', pinned=None):
        self.client = client
        self.hook_code = hook_code
        self.contract = contract or ''
        self.pinned = pinned
        if pinned and (pinned.get('source') != 'tencent_wiki'
                       or pinned.get('hook_code') != hook_code or pinned.get('contract') != self.contract):
            raise UserError(client.env._('Knowledge references have been upgraded. Reopen the AI session from the business page.'))

    def _post(self, operation, **values):
        parts = urlsplit(self.client.api_url)
        endpoint = urlunsplit((parts.scheme, parts.netloc, '/odoo-wiki/v1/' + operation, '', ''))
        body = {'hook_code': self.hook_code, 'contract': self.contract,
                'agent_name': self.client._connection().agent_name, **values}
        response = None
        deadline = time.monotonic() + 30
        try:
            response = self.client._http_session().post(
                endpoint, headers=self.client.headers(), json=body, timeout=(5, 28),
                stream=True, allow_redirects=False,
            )
            if not 200 <= response.status_code < 300:
                if operation == 'identity':
                    raise UserError(self.client.env._('Business identity or knowledge validation failed (HTTP %s). Check active team membership, your agent, business task and knowledge permissions.', response.status_code))
                raise UserError(self.client.env._('Wiki access was denied. Check user permissions, the contract and the approved knowledge version. The draft was not changed.'))
            chunks, size = [], 0
            for chunk in response.iter_content(8192):
                size += len(chunk)
                if size > MAX_RESPONSE or time.monotonic() > deadline:
                    raise UserError(self.client.env._('The Wiki response is too large or timed out. Narrow the search scope.'))
                chunks.append(chunk)
            result = json.loads(b''.join(chunks))
            if type(result) is not dict or result.get('code') != 0 or type(result.get('data')) is not dict:
                raise ValueError('Invalid Wiki response')
            data = result['data']
            if operation == 'identity':
                return data
            catalog = data.get('catalog')
            if not isinstance(catalog, list) or len(catalog) != 2:
                raise ValueError('Invalid Wiki catalog')
            if self.pinned and catalog != self.pinned.get('catalog'):
                raise UserError(self.client.env._('The cloud knowledge version or approval status has changed. Reopen the AI session.'))
            return data
        except (requests.RequestException, ValueError, KeyError, RecursionError) as error:
            raise UserError(self.client.env._('The native Wiki connection or content verification failed. Check the knowledge service.')) from error
        finally:
            if response is not None:
                response.close()

    def identity(self):
        return self._post('identity')

    def context(self):
        data = self._post('context')
        if (data.get('source') != 'tencent_wiki' or data.get('hook_code') != self.hook_code
                or data.get('contract') != self.contract):
            raise UserError(self.client.env._('The knowledge scope does not match the current entry point.'))
        return self.pinned or {**data, 'pages': []}

    def search(self, query):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 256:
            raise UserError(self.client.env._('Enter a knowledge search query of 1 to 256 characters.'))
        data = self._post('search', query=query)
        if not isinstance(data.get('results'), list) or len(data['results']) > 16:
            raise UserError(self.client.env._('Invalid Wiki search result format.'))
        return data['results']

    def read(self, page):
        data = self._post('read', page=page)
        body, reference = data.get('content'), data.get('reference')
        if (not isinstance(body, str) or type(reference) is not dict
                or reference.get('scope') != page['scope'] or reference.get('ref') != page['ref']
                or reference.get('sha256') != hashlib.sha256(body.encode()).hexdigest()):
            raise UserError(self.client.env._('Wiki content or source digest verification failed.'))
        return body, reference

    def verify(self):
        pages = (self.pinned or {}).get('pages')
        if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
            raise UserError(self.client.env._('Search and read the complete general rules, domain specifications and matching examples first.'))
        domains = [book['scope'] for book in self.pinned['catalog'] if book['scope'] != 'common']
        roles = {(page.get('scope'), page.get('role')) for page in pages}
        read_pages = {(page.get('scope'), page.get('ref')) for page in pages}
        if not {('common', ref) for ref in REQUIRED_GUIDANCE}.issubset(read_pages):
            raise UserError(self.client.env._('Search and read the complete general generation steps and requirements clarification rules for the five entry points before submitting a draft.'))
        if len(domains) != 1 or not {('common', 'guidance'), (domains[0], 'specification'),
                                    (domains[0], 'example')}.issubset(roles):
            raise UserError(self.client.env._('Read the complete general generation rules, domain specifications and at least one matching example before submitting a draft.'))
        references = [{k: v for k, v in page.items() if k != 'bytes'} for page in pages]
        if self._post('verify', references=references).get('valid') is not True:
            raise UserError(self.client.env._('Knowledge source verification failed. The draft was not changed.'))
