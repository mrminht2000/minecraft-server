import unittest

from src.personality import PERSONALITIES, evaluate_message_resonance


class TestC1WordBoundaryMatching(unittest.TestCase):
    def test_innocent_words_never_penalize_trust_for_any_npc(self):
        innocent = [
            "when",
            "then",
            "whatever",
            "believe",
            "người ơi",
            "bây giờ",
            "người ơi cho hỏi bây giờ là mấy giờ",
            "when I believe whatever happens then",
        ]
        all_npcs = list(PERSONALITIES.keys()) + ["default", "unknown_npc"]
        for npc_id in all_npcs:
            for msg in innocent:
                res = evaluate_message_resonance(npc_id, msg, 0, "neutral")
                self.assertEqual(
                    res.matched_dislikes,
                    [],
                    f"NPC {npc_id} falsely penalized {msg!r} via dislikes={res.matched_dislikes}",
                )
                self.assertGreaterEqual(
                    res.resonance_trust_delta,
                    0,
                    f"NPC {npc_id} reduced trust for innocent msg {msg!r}: {res}",
                )

    def test_standalone_insult_still_penalizes(self):
        res_eldrin = evaluate_message_resonance("eldrin", "ngu", 0, "neutral")
        self.assertIn("ngu", res_eldrin.matched_dislikes)
        self.assertLess(res_eldrin.resonance_trust_delta, 0)

        res_sentence = evaluate_message_resonance("eldrin", "ông này ngu quá", 0, "neutral")
        self.assertIn("ngu", res_sentence.matched_dislikes)
        self.assertLess(res_sentence.resonance_trust_delta, 0)

    def test_accented_vietnamese_keyword_respects_accents(self):
        # Ensure _matches_word_or_phrase matches accented keyword on accented input,
        # and only falls back to unaccented when whole player message has no accents.
        from src.personality import _matches_word_or_phrase, _norm

        # Accented keyword "bẫy" vs accented message "bây giờ" -> False
        raw1 = "bây giờ"
        self.assertFalse(_matches_word_or_phrase("bẫy", raw1, _norm(raw1), True))
        # Accented keyword "bẫy" vs accented message "đặt bẫy" -> True
        raw2 = "đặt bẫy"
        self.assertTrue(_matches_word_or_phrase("bẫy", raw2, _norm(raw2), True))
        # Accented keyword "bẫy" vs unaccented message "dat bay" -> True
        raw3 = "dat bay"
        self.assertTrue(_matches_word_or_phrase("bẫy", raw3, _norm(raw3), False))


if __name__ == "__main__":
    unittest.main()
