// Purpose: the lead sponsor of each trial.
// Params:  $rows = [{nct, name, class}]
// Returns: nothing

UNWIND $rows AS r
MATCH (t:Trial {nct: r.nct})
MERGE (s:Sponsor {name: r.name})
SET s.class = r.class
MERGE (t)-[:SPONSORED_BY]->(s)
