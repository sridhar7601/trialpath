// Purpose: MeSH disease descriptors (branch C) as Condition nodes.
// Params:  $rows = [{meshId, name, treeNumbers}]
// Returns: nothing

UNWIND $rows AS r
MERGE (c:Condition {meshId: r.meshId})
SET c.name = r.name, c.treeNumbers = r.treeNumbers
