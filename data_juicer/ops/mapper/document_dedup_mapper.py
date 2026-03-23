# Most of the code has been modified from existing mappers

import re
from ..base_op import OPERATORS, Mapper


@OPERATORS.register_module("document_dedup_mapper")
class DocumentDedupMapper(Mapper):
    """Removes duplicate sentences within each document.

    This mapper splits text into sentences based on punctuation marks (Chinese: .!? and English: .!?),
    removes exact duplicate sentences while preserving the order of first occurrence,
    and records deduplication statistics."""

    _batched_op = True

    def __init__(self, *args, **kwargs):
        """
        Initialization method.

        :param args: extra args
        :param kwargs: extra args
        """
        super().__init__(*args, **kwargs)

    def _split_sentences(self, text):
        """Split text into sentences based on punctuation marks."""
        # Split by sentence-ending punctuation (Chinese: .!? and English: .!?)
        # Using Unicode code points to avoid encoding issues
        # \u3002 = 。 (Chinese period), \uff01 = ！, \uff1f = ？
        sentences = re.split(r'(?<=[\u3002\uff01\uff1f.!?])\s*', text)
        return [s.strip() for s in sentences if s.strip()]

    def _deduplicate_sentences(self, sentences):
        """Remove duplicate sentences while preserving order."""
        seen = set()
        unique_sentences = []
        for sentence in sentences:
            if sentence not in seen:
                seen.add(sentence)
                unique_sentences.append(sentence)
        return unique_sentences

    def process_batched(self, samples):
        original_counts = []
        deduplicated_counts = []
        removed_duplicates = []

        for idx, text in enumerate(samples[self.text_key]):
            sentences = self._split_sentences(text)
            original_count = len(sentences)

            unique_sentences = self._deduplicate_sentences(sentences)
            deduplicated_count = len(unique_sentences)

            samples[self.text_key][idx] = " ".join(unique_sentences)

            original_counts.append(original_count)
            deduplicated_counts.append(deduplicated_count)
            removed_duplicates.append(original_count - deduplicated_count)

        samples[f"{self.text_key}_original_sentence_count"] = original_counts
        samples[f"{self.text_key}_deduplicated_sentence_count"] = deduplicated_counts
        samples[f"{self.text_key}_removed_duplicates"] = removed_duplicates

        return samples
