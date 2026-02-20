def compare_er_structure(db_entities, db_relationships, user_entities, user_relationships):
    """
    Compares the structure of the ER diagram.
    """
    # 1. Compare Entities
    db_ent_map = {e['id']: e for e in db_entities}
    user_ent_map = {e['id']: e for e in user_entities}

    added_entities = [e for eid, e in user_ent_map.items() if eid not in db_ent_map]
    removed_entities = [e for eid, e in db_ent_map.items() if eid not in user_ent_map]

    # 2. Compare Relationships
    def get_rel_key(rel):
        return (rel.get('from_entity') or rel.get('from'), 
                rel.get('to_entity') or rel.get('to'), 
                rel.get('name'))

    db_rel_map = {get_rel_key(r): r for r in db_relationships}
    user_rel_map = {get_rel_key(r): r for r in user_relationships}

    added_relationships = []
    removed_relationships = []
    modified_relationships = []
    reconnected_relationships = []

    # Track relationship names to find "reconnections"
    db_rel_names = {}
    for r in db_relationships:
        name = r['name']
        if name not in db_rel_names: db_rel_names[name] = []
        db_rel_names[name].append(r)

    processed_user_keys = set()

    for key, user_rel in user_rel_map.items():
        processed_user_keys.add(key)
        if key in db_rel_map:
            db_rel = db_rel_map[key]
            if user_rel.get('type') != db_rel.get('type'):
                modified_relationships.append({
                    "relationship": key,
                    "old_type": db_rel.get('type'),
                    "new_type": user_rel.get('type')
                })
        else:
            # Check if this name existed elsewhere (reconnection)
            name = user_rel.get('name')
            if name and name in db_rel_names:
                # It exists but between different entities (since it's not in db_rel_map with same key)
                reconnected_relationships.append(user_rel)
            else:
                added_relationships.append(user_rel)

    for key, db_rel in db_rel_map.items():
        if key not in processed_user_keys:
            # Only count as removed if it wasn't reconnected
            name = db_rel.get('name')
            # If name exists in user_rel_map but with different key, it's a reconnection
            is_reconnected = any(r.get('name') == name for r in user_relationships if get_rel_key(r) != key)
            if not is_reconnected:
                removed_relationships.append(db_rel)

    return {
        "entities": {
            "added": added_entities,
            "removed": removed_entities
        },
        "relationships": {
            "added": added_relationships,
            "removed": removed_relationships,
            "modified": modified_relationships,
            "reconnected": reconnected_relationships
        }
    }
