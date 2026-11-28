// Purpose: for each trial, the three nearest sites that are recruiting, with the distance
//          from the patient in kilometres (great-circle, to the site's city).
// Params:  $ncts = trials; $patient = {latitude, longitude}
// Returns: nct, sites = [{facility, city, country, km}] nearest first

UNWIND $ncts AS nct
MATCH (t:Trial {nct: nct})-[a:AT_SITE]->(s:Site)
WHERE s.location IS NOT NULL AND (a.status IS NULL OR a.status = 'RECRUITING')
WITH t, s,
     point.distance(
       s.location,
       point({latitude: $patient.latitude, longitude: $patient.longitude})
     ) / 1000.0 AS km
ORDER BY km, s.id
WITH t, collect({facility: s.facility, city: s.city, country: s.country, km: round(km, 1)}) AS sites
RETURN t.nct AS nct, sites[0..3] AS sites
ORDER BY nct
