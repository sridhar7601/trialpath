// Purpose: which trial runs at which site, with that site's own recruitment status.
// Params:  $rows = [{nct, siteId, status}]
// Returns: nothing

UNWIND $rows AS r
MATCH (t:Trial {nct: r.nct})
MATCH (s:Site {id: r.siteId})
MERGE (t)-[a:AT_SITE]->(s)
SET a.status = r.status
