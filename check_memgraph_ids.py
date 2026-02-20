from db_memgraph import ERManager

try:
    manager = ERManager()
    with manager.driver.session() as session:
        result = session.run("MATCH (e:Entity) RETURN DISTINCT e.graph_id AS graph_id")
        ids = [record["graph_id"] for record in result]
        print(f"Graph IDs in Memgraph: {ids}")
except Exception as e:
    print(f"Error fetching IDs: {e}")
finally:
    if 'manager' in locals():
        manager.close()
