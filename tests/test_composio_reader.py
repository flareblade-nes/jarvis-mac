import unittest
from unittest.mock import Mock

from jarvis.composio_reader import ComposioReader, matching_app, parse_selection


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.sdk = Mock()
        self.sdk.tools.get_raw_composio_tool_by_slug.side_effect = lambda slug: {"slug": slug}
        self.sdk.create.return_value.execute.return_value = {
            "result_type": "completed", "data": {"items": ["example"]}
        }
        self.reader = ComposioReader(sdk_factory=lambda: self.sdk)

    def test_github_read(self):
        data, error = self.reader.read("github", "List pull requests", lambda q, schemas: {
            "tool": "GITHUB_LIST_PULL_REQUESTS", "arguments": {"owner": "a", "repo": "b"}
        })
        self.assertIsNone(error)
        self.assertEqual(data, {"items": ["example"]})
        self.sdk.create.return_value.execute.assert_called_once_with(
            tool_slug="GITHUB_LIST_PULL_REQUESTS", arguments={"owner": "a", "repo": "b"}
        )

    def test_slack_read(self):
        data, error = self.reader.read("slack", "Search Slack", lambda q, schemas: {
            "tool": "SLACK_SEARCH_MESSAGES", "arguments": {"query": "release"}
        })
        self.assertIsNone(error)
        self.assertTrue(data)
        self.sdk.create.return_value.execute.assert_called_once()

    def test_additional_connectors(self):
        for app, slug in (("notion", "NOTION_SEARCH_NOTION_PAGE"),
                          ("linear", "LINEAR_SEARCH_ISSUES"),
                          ("todoist", "TODOIST_GET_ALL_TASKS"),
                          ("trello", "TRELLO_GET_MEMBERS_BOARDS_BY_ID_MEMBER_BY_FILTER"),
                          ("google calendar", "GOOGLECALENDAR_LIST_EVENTS"),
                          ("google drive", "GOOGLEDRIVE_FIND_FILE"),
                          ("gmail", "GMAIL_FETCH_EMAILS")):
            with self.subTest(app=app):
                data, error = self.reader.read(app, "request", lambda q, schemas: {
                    "tool": slug, "arguments": {}
                })
                self.assertIsNone(error)
                self.assertTrue(data)

    def test_unknown_selection_and_failure(self):
        _, error = self.reader.read("slack", "request", lambda q, schemas: {"tool": "UNKNOWN"})
        self.assertTrue(error)
        self.sdk.create.return_value.execute.assert_not_called()
        self.sdk.create.return_value.execute.return_value = {"result_type": "failed"}
        _, error = self.reader.read("slack", "request", lambda q, schemas: {
            "tool": "SLACK_SEARCH_MESSAGES", "arguments": {}
        })
        self.assertTrue(error)

    def test_routing_and_invalid_json(self):
        self.assertEqual(matching_app("List my GitHub pull requests"), "github")
        self.assertEqual(matching_app("Search Slack for release"), "slack")
        self.assertIsNone(matching_app("What is GitHub?"))
        self.assertIsNone(matching_app("Send a Slack message"))
        self.assertIsNone(matching_app("Read my Gmail"))
        self.assertEqual(matching_app("Read Gmail via Composio"), "gmail")
        self.assertIsNone(parse_selection("not json"))


if __name__ == "__main__":
    unittest.main()
