// Remote tile sources. All free and keyless; terms are summarised in README.md.

export const MAPLIBRE_VERSION = '6.21.0';

// Vector basemap (roads, labels, water, landcover). OpenMapTiles schema.
export const BASEMAP_STYLE = 'https://tiles.openfreemap.org/styles/liberty';

// Terrarium-encoded elevation tiles. Pick with ?dem=<key> in the URL.
export const DEM_SOURCES = {
  // 10 m over the US (3DEP), 30 m global. Serves z16 over the US, z15 in Canada,
  // and 404s over open ocean. The US data is fully resolved by z14 (512 px
  // tiles, ~7 m/px at 40°N), so cap there and let MapLibre overzoom.
  mapterhorn: {
    type: 'raster-dem',
    tiles: ['https://tiles.mapterhorn.com/{z}/{x}/{y}.webp'],
    tileSize: 512,
    maxzoom: 14,
    encoding: 'terrarium',
    attribution: '<a href="https://mapterhorn.com/attribution" target="_blank">© Mapterhorn</a>',
  },
  // Mapzen/Tilezen Terrain Tiles on AWS Open Data. Static since 2017.
  aws: {
    type: 'raster-dem',
    tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'],
    tileSize: 256,
    maxzoom: 15,
    encoding: 'terrarium',
    attribution:
      '<a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" target="_blank">' +
      'Terrain Tiles</a>: 3DEP, SRTM and GMTED2010 courtesy of the U.S. Geological Survey',
  },
};
export const DEFAULT_DEM = 'mapterhorn';
