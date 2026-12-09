// Point-in-polygon lookup for the state under the cursor.

function ringContains(ring, x, y) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// Even-odd over all rings of a polygon, so holes work.
function polygonContains(rings, x, y) {
  let inside = false;
  for (const r of rings) if (ringContains(r, x, y)) inside = !inside;
  return inside;
}

function bbox(geom) {
  const b = [Infinity, Infinity, -Infinity, -Infinity];
  const polys = geom.type === 'Polygon' ? [geom.coordinates] : geom.coordinates;
  for (const p of polys)
    for (const [x, y] of p[0]) {
      if (x < b[0]) b[0] = x;
      if (y < b[1]) b[1] = y;
      if (x > b[2]) b[2] = x;
      if (y > b[3]) b[3] = y;
    }
  return b;
}

export class StateIndex {
  constructor(featureCollection) {
    this.items = featureCollection.features.map((f) => ({
      props: f.properties,
      bbox: bbox(f.geometry),
      polys: f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.coordinates,
    }));
  }

  /** Properties of the state containing (lng, lat), or null. */
  at(lng, lat) {
    for (const it of this.items) {
      const b = it.bbox;
      if (lng < b[0] || lng > b[2] || lat < b[1] || lat > b[3]) continue;
      for (const p of it.polys) if (polygonContains(p, lng, lat)) return it.props;
    }
    return null;
  }
}
