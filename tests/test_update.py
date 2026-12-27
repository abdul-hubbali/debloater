import io
import unittest
import urllib.error

from debloater.update import check_update


def reply(body):
    return lambda request, timeout: io.BytesIO(body)


def fail(error):
    def opener(request, timeout):
        raise error
    return opener


class UpdateTests(unittest.TestCase):
    def test_newer_release(self):
        self.assertTrue(check_update(reply(b'{"tag_name":"v1.0.10"}'), "1.0.3")["update"])

    def test_same_release(self):
        self.assertFalse(check_update(reply(b'{"tag_name":"v1.0.3"}'), "1.0.3")["update"])

    def test_no_releases(self):
        error = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        self.assertIn("No releases", check_update(fail(error))["message"])

    def test_offline(self):
        self.assertIn("internet", check_update(fail(OSError()))["message"])
