import os
from neo4j import GraphDatabase
from dotenv import load_dotenv

load_dotenv(override=True)

MEMGRAPH_URI = os.getenv("MEMGRAPH_URI", "bolt://localhost:7687")
MEMGRAPH_USER = os.getenv("MEMGRAPH_USER", "")
MEMGRAPH_PASSWORD = os.getenv("MEMGRAPH_PASSWORD", "")

class ERManager:
    def __init__(self, uri=MEMGRAPH_URI, auth=(MEMGRAPH_USER, MEMGRAPH_PASSWORD)):
        self.driver = GraphDatabase.driver(uri, auth=auth)

    def close(self):
        self.driver.close()

    def get_entities(self, graph_id):
        """
        Fetches all entities for a given graph_id.
        Returns a list of dicts with id and name.
        """
        with self.driver.session() as session:
            result = session.run(
                "MATCH (e:Entity {graph_id: $graph_id}) RETURN e.id AS id, e.name AS name",
                graph_id=graph_id
            )
            return [record.data() for record in result]

    def get_relationships(self, graph_id):
        """
        Fetches all relationships for a given graph_id.
        Returns a list of dicts with from, to, name, type properties.
        """
        with self.driver.session() as session:
            result = session.run(
                """
                MATCH (a:Entity {graph_id: $graph_id})-[r:RELATIONSHIP {graph_id: $graph_id}]->(b:Entity {graph_id: $graph_id})
                RETURN a.id AS from_entity, b.id AS to_entity, r.name AS name, r.type AS type
                """,
                graph_id=graph_id
            )
            return [record.data() for record in result]
