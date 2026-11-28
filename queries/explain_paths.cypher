// Purpose: the evidence behind a trial's verdict: for each criterion that the patient's
//          facts touch, the path through the graph from what the patient has to the
//          concept the criterion is about.
// Params:  $nct = one trial; $patient = {conditionMeshIds, conceptIds}
// Returns: id (criterion), concept, how ('HAS' or 'CONTRADICTS'),
//          names (node names along the path, patient fact first), rels (relationship types)

MATCH (t:Trial {nct: $nct})-[:HAS_CRITERION]->(c:Criterion)-[:ABOUT]->(k:Concept)
CALL (k) {
  MATCH (pc:Condition)
  WHERE pc.meshId IN $patient.conditionMeshIds
  MATCH path = (pc) (()-[:BROADER]->()){0,12} (:Condition)<-[:SAME_AS]-(k)
  RETURN [n IN nodes(path) | n.name] AS names,
         [r IN relationships(path) | type(r)] AS rels, 'HAS' AS how
  UNION ALL
  MATCH (pk:Concept)
  WHERE pk.id IN $patient.conceptIds
  MATCH path = (pk) (()-[:BROADER]->()){0,6} (k)
  RETURN [n IN nodes(path) | n.name] AS names,
         [r IN relationships(path) | type(r)] AS rels, 'HAS' AS how
  UNION ALL
  MATCH (pk:Concept)
  WHERE pk.id IN $patient.conceptIds
  MATCH path = (pk) (()-[:BROADER]->()){0,6} (:Concept)-[:CONTRADICTS]-(k)
  RETURN [n IN nodes(path) | n.name] AS names,
         [r IN relationships(path) | type(r)] AS rels, 'CONTRADICTS' AS how
}
RETURN c.id AS id, k.name AS concept, how, names, rels
ORDER BY id, size(names)
