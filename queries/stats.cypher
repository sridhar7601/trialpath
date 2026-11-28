// Purpose: what is in the graph. Three statements:
//          1. nodes per label  2. relationships per type
//          3. the conditions with the most trials, counting a trial for every ancestor of the
//             conditions it studies (a breast cancer trial also counts for "Neoplasms").
// Params:  $limit = how many conditions to list in statement 3
// Returns: 1. label, nodes  2. type, relationships  3. condition, meshId, trials

MATCH (n)
UNWIND labels(n) AS label
RETURN label, count(*) AS nodes
ORDER BY label;

MATCH ()-[r]->()
RETURN type(r) AS type, count(*) AS relationships
ORDER BY type;

MATCH (t:Trial)-[:STUDIES]->(:Condition)-[:BROADER]->{0,15}(c:Condition)
WITH c, count(DISTINCT t) AS trials
RETURN c.name AS condition, c.meshId AS meshId, trials
ORDER BY trials DESC, condition
LIMIT $limit
