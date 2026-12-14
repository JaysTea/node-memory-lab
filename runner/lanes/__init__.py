"""The lanes the runner knows, by name. A lane is a class that can be built with no arguments."""
from lanes.graph_rag import GraphRag
from lanes.node_memory import NodeMemoryLane
from lanes.plain_rag import PlainRag


class PlainRagNoReplies(PlainRag):
    """Plain RAG that keeps only the log's tells and chatter: questions and replies are not stored as notes.
    Not in the default run; it is here to show what storing replies costs or gains."""
    name = "plain-rag-no-replies"

    def __init__(self):
        super().__init__(store_replies=False)


LANES = {
    "plain-rag": PlainRag,
    "graph-rag": GraphRag,
    "node-memory": NodeMemoryLane,
    "plain-rag-no-replies": PlainRagNoReplies,
}
