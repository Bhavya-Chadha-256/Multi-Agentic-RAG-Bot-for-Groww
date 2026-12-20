"""The drafter's output (task 2.6): a translation of lib/schema.ts for the capstone's draft format.

The nutrition bot returned an answer and claims. The capstone drafter returns at most three sentences
and the ID of the one chunk it cites; code renders the reply, the source line and the footer.
"""

from __future__ import annotations

from pydantic import BaseModel


class ChatResponse(BaseModel):
    sentences: list[str]
    citation_chunk_id: str
