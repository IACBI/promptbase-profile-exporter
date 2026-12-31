import unittest

from promptbase_exporter.client import PromptBaseError, parse_profile_input


class ParseProfileInputTests(unittest.TestCase):
    def test_a_url_python_cannot_parse_is_a_clear_error(self):
        # Found by fuzzing: urlparse raises ValueError for an unclosed "[".
        for raw in ("https://[x", "https://[x/profile/acb", "http://]"):
            with self.subTest(raw=raw), \
                    self.assertRaisesRegex(PromptBaseError, "valid profile URL"):
                parse_profile_input(raw)

    def test_a_bare_at_sign_or_profile_path_names_no_profile(self):
        for raw in ("@", "@@", "https://promptbase.com/profile/@"):
            with self.subTest(raw=raw), self.assertRaisesRegex(PromptBaseError, "empty"):
                parse_profile_input(raw)

    def test_full_url(self):
        self.assertEqual(
            parse_profile_input("https://promptbase.com/profile/acb"),
            "acb",
        )

    def test_profile_path(self):
        self.assertEqual(parse_profile_input("profile/acb"), "acb")

    def test_username(self):
        self.assertEqual(parse_profile_input("acb"), "acb")

    def test_at_username(self):
        self.assertEqual(parse_profile_input("@acb"), "acb")

    def test_url_without_scheme(self):
        for value in (
            "promptbase.com/profile/acb",
            "www.promptbase.com/profile/acb/",
            "PromptBase.com/profile/@acb?via=share",
        ):
            with self.subTest(value=value):
                self.assertEqual(parse_profile_input(value), "acb")

    def test_url_without_scheme_still_requires_a_profile_path(self):
        with self.assertRaises(PromptBaseError):
            parse_profile_input("promptbase.com/prompt/some-slug")


class ProfilePathTests(unittest.TestCase):
    def test_a_path_is_read_like_the_path_of_a_url(self):
        for value in ("/profile/acb", "profile/acb/", "profile/acb?x=1", "profile/acb#top",
                      "profile/acb/prompts", "/Profile/@acb/prompts?x=1"):
            with self.subTest(value=value):
                self.assertEqual(parse_profile_input(value), "acb")

    def test_a_percent_encoded_username_is_decoded(self):
        for value in ("https://promptbase.com/profile/foo%20bar", "profile/foo%20bar",
                      "promptbase.com/profile/%40foo%20bar"):
            with self.subTest(value=value):
                self.assertEqual(parse_profile_input(value), "foo bar")
        self.assertEqual(parse_profile_input("profile/%C3%BCn%C3%AF"), "\u00fcn\u00ef")

    def test_a_username_given_bare_is_not_decoded(self):
        self.assertEqual(parse_profile_input("100%25"), "100%25")

    def test_a_username_is_never_cut_or_refused_for_an_unusual_character(self):
        for value, username in (
            ("profile/foo;bar", "foo;bar"),
            ("https://promptbase.com/profile/foo;bar?x=1", "foo;bar"),
            ("profile/a%E2%80%8Db", "a\u200db"),
            ("https://promptbase.com/profile/a%C2%A0b", "a\u00a0b"),
        ):
            with self.subTest(value=value):
                self.assertEqual(parse_profile_input(value), username)

    def test_an_encoded_control_character_is_refused(self):
        # Decoded, it would let a profile URL start a new line of the log.
        for value in ("profile/a%0A::error::x", "profile/a%1B[2J", "profile/a%E2%80%AEb",
                      "profile/a%E2%80%A8b"):
            with self.subTest(value=value), \
                    self.assertRaisesRegex(PromptBaseError, "control character"):
                parse_profile_input(value)


class ControlCharacterTests(unittest.TestCase):
    def test_every_form_refuses_a_line_break_in_the_name(self):
        for raw in ("abc\nxyz", "@abc\u2028xyz", "abc\x1bxyz", "profile/abc%0Axyz"):
            with self.subTest(raw=raw), \
                    self.assertRaisesRegex(PromptBaseError, "control character"):
                parse_profile_input(raw)


if __name__ == "__main__":
    unittest.main()
