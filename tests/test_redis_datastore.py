"""Tests for searching in the vector database, without Redis Stack, keys or network."""

import unittest
from unittest.mock import Mock, patch

from sic_framework.services.datastore import redis_datastore
from sic_framework.services.datastore.redis_datastore import QueryVectorDBRequest

# The same answer of Redis Stack to FT.SEARCH, in the two protocols. redis-py 8 uses RESP3 by default.
RESP2_REPLY = [
    2,
    b"vec:docs:default:a:0",
    [b"score", b"0", b"doc_path", b"a.pdf", b"chunk_id", b"0", b"content", b"hello robots "],
    b"vec:docs:default:b:3",
    [b"score", b"0.25", b"doc_path", b"b.pdf", b"chunk_id", b"3", b"content", b"caf\xc3\xa9"],
]
RESP3_REPLY = {
    b"attributes": [],
    b"format": b"STRING",
    b"results": [
        {
            b"id": b"vec:docs:default:a:0",
            b"extra_attributes": {
                b"score": b"0", b"doc_path": b"a.pdf", b"chunk_id": b"0", b"content": b"hello robots ",
            },
            b"values": [],
        },
        {
            b"id": b"vec:docs:default:b:3",
            b"extra_attributes": {
                b"score": b"0.25", b"doc_path": b"b.pdf", b"chunk_id": b"3", b"content": b"caf\xc3\xa9",
            },
            b"values": [],
        },
    ],
    b"total_results": 2,
    b"warning": [],
}


class QueryVectorDBTest(unittest.TestCase):
    def query(self, reply):
        connection = Mock()
        connection.execute_command.return_value = reply
        request = QueryVectorDBRequest(index_name="docs", query_text="hello", openai_api_key="unused")
        with patch.object(redis_datastore, "_openai_embed_text", return_value=[1.0, 2.0]):
            return redis_datastore._query_vector_db(connection, request)

    def test_same_results_in_both_protocols(self):
        expected = {
            "index": "docs",
            "total": 2,
            "results": [
                {"doc_id": "vec:docs:default:a:0", "score": 0.0, "doc_path": "a.pdf", "chunk_id": "0",
                 "content": "hello robots"},
                {"doc_id": "vec:docs:default:b:3", "score": 0.25, "doc_path": "b.pdf", "chunk_id": "3",
                 "content": "café"},
            ],
        }
        for name, reply in (("RESP2", RESP2_REPLY), ("RESP3", RESP3_REPLY)):
            with self.subTest(name):
                self.assertEqual(self.query(reply), expected)

    def test_nothing_found_in_both_protocols(self):
        for name, reply in (("RESP2", [0]), ("RESP3", {b"results": [], b"total_results": 0})):
            with self.subTest(name):
                self.assertEqual(self.query(reply), {"index": "docs", "total": 0, "results": []})


if __name__ == "__main__":
    unittest.main()
