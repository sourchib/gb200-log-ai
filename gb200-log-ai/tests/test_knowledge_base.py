from __future__ import annotations

import unittest
from unittest.mock import patch

from src.knowledge_base import SOP_PATH, XID_CATALOG_PATH, build_reference_context
from src.prefilter import LogSnippet


class KnowledgeBaseTests(unittest.TestCase):
    def test_reference_files_are_loaded_from_dokumen_xid(self) -> None:
        self.assertEqual(SOP_PATH.parent.name, "dokumen_xid")
        self.assertEqual(XID_CATALOG_PATH.parent, SOP_PATH.parent)
        self.assertEqual(SOP_PATH.name, "SOP GB200 All.pdf")
        self.assertEqual(XID_CATALOG_PATH.name, "Xid-Catalog.xlsx")

    def test_context_uses_matching_xid_row_and_relevant_sop_page(self) -> None:
        rows = (
            {
                "Type (XID/SXID)": "XID",
                "Code": "79",
                "Mnemonic": "GPU_HAS fallen off the bus",
                "Applies to GB-x00": "YES",
                "Tenant In-Operation Action": "CONTACT_SUPPORT",
            },
            {
                "Type (XID/SXID)": "XID",
                "Code": "31",
                "Mnemonic": "Unrelated XID",
            },
        )
        snippet = LogSnippet(
            source_file="gpu.log",
            start_line=1,
            end_line=1,
            score=10,
            matched_signals=["Xid 79"],
            content="1: Xid 79 GPU error",
        )
        with (
            patch("src.knowledge_base._load_xid_rows", return_value=rows),
            patch(
                "src.knowledge_base._load_sop_pages",
                return_value=("GPU HMC SDR Xid 79 recovery procedure.", "Generic text."),
            ),
        ):
            context = build_reference_context([snippet])

        self.assertIn("Code: 79", context)
        self.assertIn("GPU_HAS fallen off the bus", context)
        self.assertIn("Halaman 1", context)
        self.assertNotIn("Unrelated XID", context)


if __name__ == "__main__":
    unittest.main()
