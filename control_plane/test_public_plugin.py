import json
import os
import re
import unittest
from unittest.mock import patch

from control_plane import agent_connect, test_assistant_oauth, test_registry


class DotsOnboardingTest(unittest.TestCase):
    setUp = test_assistant_oauth.AssistantOAuthTest.setUp
    http = test_registry.RegistryPairingTest.http

    def setup_page(self):
        status, headers, _ = self.http('POST', '/portal/assistant', form={'csrf': self.csrf, 'device': 'tablet', 'provider': 'dots'}, cookie=self.cookie)
        self.assertEqual(status, 303)
        path = re.search(rb'Location: ([^\r\n]+)', headers).group(1).decode()
        return self.http('GET', path, cookie=self.cookie)

    def test_published_listing_is_the_default(self):
        with patch.dict(os.environ):
            os.environ.pop('WONDERFRAMED_CHATGPT_PLUGIN_URL', None)
            status, _, body = self.setup_page()
        self.assertEqual(status, 200)
        self.assertIn(b'https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6', body)
        self.assertNotIn(b'not publicly available yet', body)

    def test_unpublished_plugin_does_not_send_custom_connector_or_legacy_code(self):
        with patch.dict(os.environ, {'WONDERFRAMED_CHATGPT_PLUGIN_URL': ''}):
            status, _, body = self.setup_page()
        self.assertEqual(status, 200)
        self.assertIn(b'not publicly available yet', body)
        self.assertNotIn(b'/v1/connect/', body)
        self.assertNotIn(b'approval_code', body)
        self.assertNotIn(b'copy-setup', body)
        self.assertNotIn(b'plugin_asdk_app_6b1b49d986808191991ece683e965b85', body)

    def test_configured_public_listing_has_customer_steps(self):
        listing = 'https://chatgpt.com/plugins/Plugin_' + 'f' * 32
        with patch.dict(os.environ, {'WONDERFRAMED_CHATGPT_PLUGIN_URL': listing}):
            status, _, body = self.setup_page()
        self.assertEqual(status, 200)
        self.assertIn(listing.encode(), body)
        self.assertIn(b'Kitchen', body)
        self.assertIn(b'Install Wonderframed', body)
        self.assertIn(b'Approve your tablet', body)
        self.assertNotIn(b'approval_code', body)
        self.assertNotIn(b'/v1/connect/', body)
        self.assertNotIn(b'client_id', body)

    def test_public_link_config_rejects_arbitrary_hosts_and_query_tokens(self):
        for value in ('https://evil.example/plugins/Plugin_' + 'a' * 32,
                'https://chatgpt.com/plugins/Plugin_' + 'a' * 32 + '?token=secret',
                'https://chatgpt.com/connector_platform_oauth_redirect'):
            with patch.dict(os.environ, {'WONDERFRAMED_CHATGPT_PLUGIN_URL': value}):
                with self.assertRaises(ValueError):
                    agent_connect.public_chatgpt_plugin_url()
