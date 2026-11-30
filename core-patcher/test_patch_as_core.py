import hashlib
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import patch_as_core as patcher


class PatchCoreUnitTests(unittest.TestCase):
    def test_embedded_leaf_bytes_match_pinned_sha256(self):
        self.assertEqual(len(patcher.PREDICATES_BYTES), 344)
        self.assertEqual(hashlib.sha256(patcher.PREDICATES_BYTES).hexdigest(), patcher.PREDICATES_SHA)
        self.assertEqual(len(patcher.PIXEL_BYTES), 176)
        self.assertEqual(hashlib.sha256(patcher.PIXEL_BYTES).hexdigest(), patcher.PIXEL_SHA)

    def test_unknown_binary_is_rejected_fail_closed(self):
        with self.assertRaises(ValueError):
            patcher.patch_core(b"not-an-official-as-core")

    def test_branch_word_encoding_matches_expected_a32_beq(self):
        word = patcher.branch_word(0x83760, 0x320400)
        self.assertEqual(word >> 24, 0x0A)
        delta = word & 0xFFFFFF
        target = 0x83760 + 8 + 4 * (delta - (1 << 24) if delta & (1 << 23) else delta)
        self.assertEqual(target, 0x320400)

    def test_corrupted_leaf_is_rejected(self):
        with self.assertRaises(ValueError):
            patcher.patch_core(b"x", predicates=b"\0" * 344)
        with self.assertRaises(ValueError):
            patcher.patch_core(b"x", pixel=b"\0" * 176)


if __name__ == "__main__":
    unittest.main()
