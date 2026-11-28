// Purpose: candidate trials by the graph route. From each of the patient's conditions, walk
//          up the MeSH hierarchy (0 to 3 BROADER steps) to every trial that studies that
//          condition or a broader one, and one or two steps down to trials that study a
//          narrower form of it. Then apply the hard filters: recruiting, age, sex.
// Params:  $patient = {age, sex, conditionMeshIds, ...}   (the patient is never stored)
//          $limit   = most candidates to return
// Returns: nct, hops (0 = the trial studies exactly the patient's condition),
//          via (condition names from the patient's condition to the studied one)

CALL () {
  MATCH (pc:Condition)
  WHERE pc.meshId IN $patient.conditionMeshIds
  MATCH path = (pc) (()-[:BROADER]->()){0,3} (studied:Condition)<-[:STUDIES]-(t:Trial)
  RETURN t, length(path) - 1 AS hops, [n IN nodes(path)[0..-1] | n.name] AS via
  UNION ALL
  MATCH (pc:Condition)
  WHERE pc.meshId IN $patient.conditionMeshIds
  MATCH path = (t:Trial)-[:STUDIES]->(studied:Condition) (()-[:BROADER]->()){1,2} (pc)
  RETURN t, length(path) AS hops, reverse([n IN nodes(path)[1..] | n.name]) AS via
}
WITH t, hops, via
WHERE t.status = 'RECRUITING'
  AND (t.minAgeYears IS NULL OR $patient.age >= t.minAgeYears)
  AND (t.maxAgeYears IS NULL OR $patient.age <= t.maxAgeYears)
  AND (t.sex = 'ALL' OR t.sex = $patient.sex)
WITH t, hops, via
ORDER BY hops, size(via)
WITH t, collect({hops: hops, via: via})[0] AS best
RETURN t.nct AS nct, best.hops AS hops, best.via AS via
ORDER BY hops, nct
LIMIT $limit
