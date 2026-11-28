// Purpose: what a result card shows for each trial.
// Params:  $ncts = trials
// Returns: nct, title, phase, conditions, criteriaCount, sponsor, interventions

UNWIND $ncts AS nct
MATCH (t:Trial {nct: nct})
OPTIONAL MATCH (t)-[:SPONSORED_BY]->(s:Sponsor)
RETURN t.nct AS nct, t.title AS title, t.phase AS phase, t.conditions AS conditions,
       t.criteriaCount AS criteriaCount, s.name AS sponsor,
       COLLECT { MATCH (t)-[:TESTS]->(i:Intervention) RETURN i.name ORDER BY i.name LIMIT 6 }
         AS interventions
ORDER BY nct
