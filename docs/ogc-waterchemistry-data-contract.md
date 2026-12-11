# Contract Details

| **Item** | **Value** |
| --- | --- |
| Contract Version | 1.0.0 |
| Status | Draft |
| Provider | OcotilloAPI |
| Consumers | WeaverAPI, public users |
| Standards | OGC API - EDR 1.1 (OGC 19-086r6), CoverageJSON (OGC 21-069r2), GeoJSON (RFC 7946) |
| Base path | `/ogcapi/collections/water_chemistry` |
| Authentication | None, public data only for `/ogcapi/...`. |

# Purpose
The purpose of this document is to determine and record the shape of the `/water_chemistry` OGC EDR API endpoints. These endpoints will be used by external sources and so the schemas defined herein will act as the source of truth for how it will be shaped by OcotilloAPI and how it will be consumed by others (e.g. WeaverAPI).

# /water_chemistry

## Data
The data served by the `/water_chemistry` OGC EDR endpoints will consist of

- Well information and water chemistry observations.
- Public data for `/ogcapi/collections/water_chemistry/` endpoints. This is determined for an observation via the `thing` where it was measured; the observation is public is `thing.release_status == "public"` else it is private.
- Both real and `null` values. An observation always has an associated qualifier, which may or may not be `null`. If an observation is `null` it must have a non-null qualifier.
- Unmapped categorical qualifiers symbols are published as-is and are not included in the categories. A warning is logged in this situation.
- Unit symbols with unmapped labels default the label to the symbol. A warning is logged in this situation. 

### Shape

#### Sites

The sites will be returned as a FeatureCollection of [GeoJSONs](https://geojson.org/) as follows

```json
{
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "id": id,
            "geometry": {
                "type": "Point",
                "coordinates": [longitude, latitude]
            },
            "properties": {
                "name": name,
                "ground_surface_elevation": elevation,
                "ground_surface_elevation_units": "m",
                "vertical_datum": "NAVD88",
                "well_depth": well_depth,
                "well_depth_units": "ft",
                "thing_type": thing_type,
                "geologic_formation": {
                    "code": code,
                    "description": description
                },
                "alternate_ids": [
                    {
                        "id": id,
                        "relation": relation,
                        "organization": organization
                    }
                ]
            }
        }
    ]
}
```

where, for the following, `id` is at `features[].id` and all other fields are under `features[].properties`

| **Field** | **Type** | **Description** |
| --- | --- | --- |
| `id` | `int` | Internal id of the well |
| `name` | `str` | The name of the well (e.g. the PointID) |
| `ground_surface_elevation` | `float` | Elevation of the ground surface where the well is located, in meters |
| `ground_surface_elevation_units` | `str` | Always `"m"` |
| `vertical_datum` | `str` | Always `"NAVD88"` |
| `well_depth` | `float` or `null` | Depth of the well, in feet |
| `well_depth_units` | `str` | Always `"ft"` |
| `thing_type` | `str` | The site type where the samples were collected |
| `geologic_formation` | `dict` | The geologic formation completion code and description |
| `alternate_ids` | `list` | Alternate ids for the well. Each element is an object with `id`, `relation`, and `organization` |

According to the standard [RFC 7946](https://www.rfc-editor.org/info/rfc7946/#section-4) the CRS must be "a geographic coordinate reference system, using the World Geodetic System 1984 (WGS 84) datum, with longitude and latitude units of decimal degrees."

#### Time series

The time series data will be returned as CoverageCollection of [CoverageJSONs](https://docs.ogc.org/cs/21-069r2/21-069r2.html) as follows

```json
{
    "type": "CoverageCollection",
    "domainType": "PointSeries",
    "parameters": {
        "3H": {
            "type": "Parameter",
            "description": {
                "en": "Tritium"
            },
            "observedProperty": {
                "id": "3H",
                "label": {
                    "en": "Tritium"
                }
            },
            "unit": {
                "symbol": "TU",
                "label": {
                    "en": "Tritium units"
                }
            }
        },
        "3H qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each 3H observation"
            },
            "observedProperty": {
                "id": "3H qualifier",
                "label": {
                    "en": "Qualifier for each 3H observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "3H:3He Age": {
            "type": "Parameter",
            "description": {
                "en": "Age of Water using dissolved gases"
            },
            "observedProperty": {
                "id": "3H:3He Age",
                "label": {
                    "en": "Age of Water using dissolved gases"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "3H:3He Age qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each 3H:3He Age observation"
            },
            "observedProperty": {
                "id": "3H:3He Age qualifier",
                "label": {
                    "en": "Qualifier for each 3H:3He Age observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ag": {
            "type": "Parameter",
            "description": {
                "en": "Silver"
            },
            "observedProperty": {
                "id": "Ag",
                "label": {
                    "en": "Silver"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ag qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ag observation"
            },
            "observedProperty": {
                "id": "Ag qualifier",
                "label": {
                    "en": "Qualifier for each Ag observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ag(total)": {
            "type": "Parameter",
            "description": {
                "en": "Silver, total, unfiltered"
            },
            "observedProperty": {
                "id": "Ag(total)",
                "label": {
                    "en": "Silver, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ag(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ag(total) observation"
            },
            "observedProperty": {
                "id": "Ag(total) qualifier",
                "label": {
                    "en": "Qualifier for each Ag(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Al": {
            "type": "Parameter",
            "description": {
                "en": "Aluminum"
            },
            "observedProperty": {
                "id": "Al",
                "label": {
                    "en": "Aluminum"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Al qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Al observation"
            },
            "observedProperty": {
                "id": "Al qualifier",
                "label": {
                    "en": "Qualifier for each Al observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Al(total)": {
            "type": "Parameter",
            "description": {
                "en": "Aluminum, total, unfiltered"
            },
            "observedProperty": {
                "id": "Al(total)",
                "label": {
                    "en": "Aluminum, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Al(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Al(total) observation"
            },
            "observedProperty": {
                "id": "Al(total) qualifier",
                "label": {
                    "en": "Qualifier for each Al(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "ALK": {
            "type": "Parameter",
            "description": {
                "en": "Alkalinity, Total"
            },
            "observedProperty": {
                "id": "ALK",
                "label": {
                    "en": "Alkalinity, Total"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "ALK qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each ALK observation"
            },
            "observedProperty": {
                "id": "ALK qualifier",
                "label": {
                    "en": "Qualifier for each ALK observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "As": {
            "type": "Parameter",
            "description": {
                "en": "Arsenic"
            },
            "observedProperty": {
                "id": "As",
                "label": {
                    "en": "Arsenic"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "As qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each As observation"
            },
            "observedProperty": {
                "id": "As qualifier",
                "label": {
                    "en": "Qualifier for each As observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "As(total)": {
            "type": "Parameter",
            "description": {
                "en": "Arsenic, total, unfiltered"
            },
            "observedProperty": {
                "id": "As(total)",
                "label": {
                    "en": "Arsenic, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "As(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each As(total) observation"
            },
            "observedProperty": {
                "id": "As(total) qualifier",
                "label": {
                    "en": "Qualifier for each As(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "AsIII": {
            "type": "Parameter",
            "description": {
                "en": "Arsenite (arsenic species)"
            },
            "observedProperty": {
                "id": "AsIII",
                "label": {
                    "en": "Arsenite (arsenic species)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "AsIII qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each AsIII observation"
            },
            "observedProperty": {
                "id": "AsIII qualifier",
                "label": {
                    "en": "Qualifier for each AsIII observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "AsV": {
            "type": "Parameter",
            "description": {
                "en": "Arsenate (arsenic species)"
            },
            "observedProperty": {
                "id": "AsV",
                "label": {
                    "en": "Arsenate (arsenic species)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "AsV qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each AsV observation"
            },
            "observedProperty": {
                "id": "AsV qualifier",
                "label": {
                    "en": "Qualifier for each AsV observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "B": {
            "type": "Parameter",
            "description": {
                "en": "Boron"
            },
            "observedProperty": {
                "id": "B",
                "label": {
                    "en": "Boron"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "B qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each B observation"
            },
            "observedProperty": {
                "id": "B qualifier",
                "label": {
                    "en": "Qualifier for each B observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "B(total)": {
            "type": "Parameter",
            "description": {
                "en": "Boron, total, unfiltered"
            },
            "observedProperty": {
                "id": "B(total)",
                "label": {
                    "en": "Boron, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "B(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each B(total) observation"
            },
            "observedProperty": {
                "id": "B(total) qualifier",
                "label": {
                    "en": "Qualifier for each B(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ba": {
            "type": "Parameter",
            "description": {
                "en": "Barium"
            },
            "observedProperty": {
                "id": "Ba",
                "label": {
                    "en": "Barium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ba qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ba observation"
            },
            "observedProperty": {
                "id": "Ba qualifier",
                "label": {
                    "en": "Qualifier for each Ba observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ba(total)": {
            "type": "Parameter",
            "description": {
                "en": "Barium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Ba(total)",
                "label": {
                    "en": "Barium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ba(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ba(total) observation"
            },
            "observedProperty": {
                "id": "Ba(total) qualifier",
                "label": {
                    "en": "Qualifier for each Ba(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Be": {
            "type": "Parameter",
            "description": {
                "en": "Beryllium"
            },
            "observedProperty": {
                "id": "Be",
                "label": {
                    "en": "Beryllium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Be qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Be observation"
            },
            "observedProperty": {
                "id": "Be qualifier",
                "label": {
                    "en": "Qualifier for each Be observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Be(total)": {
            "type": "Parameter",
            "description": {
                "en": "Beryllium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Be(total)",
                "label": {
                    "en": "Beryllium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Be(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Be(total) observation"
            },
            "observedProperty": {
                "id": "Be(total) qualifier",
                "label": {
                    "en": "Qualifier for each Be(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Br": {
            "type": "Parameter",
            "description": {
                "en": "Bromide"
            },
            "observedProperty": {
                "id": "Br",
                "label": {
                    "en": "Bromide"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Br qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Br observation"
            },
            "observedProperty": {
                "id": "Br qualifier",
                "label": {
                    "en": "Qualifier for each Br observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "C13r": {
            "type": "Parameter",
            "description": {
                "en": "13C:12C ratio"
            },
            "observedProperty": {
                "id": "C13r",
                "label": {
                    "en": "13C:12C ratio"
                }
            },
            "unit": {
                "symbol": "per mil",
                "label": {
                    "en": "per mil (o/oo) or parts per thousand"
                }
            }
        },
        "C13r qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each C13r observation"
            },
            "observedProperty": {
                "id": "C13r qualifier",
                "label": {
                    "en": "Qualifier for each C13r observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "C14": {
            "type": "Parameter",
            "description": {
                "en": "14C content, pmc"
            },
            "observedProperty": {
                "id": "C14",
                "label": {
                    "en": "14C content, pmc"
                }
            },
            "unit": {
                "symbol": "pmc",
                "label": {
                    "en": "percent modern carbon"
                }
            }
        },
        "C14 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each C14 observation"
            },
            "observedProperty": {
                "id": "C14 qualifier",
                "label": {
                    "en": "Qualifier for each C14 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "C14_corrected": {
            "type": "Parameter",
            "description": {
                "en": "Corrected C14 in years"
            },
            "observedProperty": {
                "id": "C14_corrected",
                "label": {
                    "en": "Corrected C14 in years"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "C14_corrected qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each C14_corrected observation"
            },
            "observedProperty": {
                "id": "C14_corrected qualifier",
                "label": {
                    "en": "Qualifier for each C14_corrected observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "C14_years": {
            "type": "Parameter",
            "description": {
                "en": "Uncorrected C14 age"
            },
            "observedProperty": {
                "id": "C14_years",
                "label": {
                    "en": "Uncorrected C14 age"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "C14_years qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each C14_years observation"
            },
            "observedProperty": {
                "id": "C14_years qualifier",
                "label": {
                    "en": "Qualifier for each C14_years observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ca": {
            "type": "Parameter",
            "description": {
                "en": "Calcium"
            },
            "observedProperty": {
                "id": "Ca",
                "label": {
                    "en": "Calcium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ca qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ca observation"
            },
            "observedProperty": {
                "id": "Ca qualifier",
                "label": {
                    "en": "Qualifier for each Ca observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ca(total)": {
            "type": "Parameter",
            "description": {
                "en": "Calcium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Ca(total)",
                "label": {
                    "en": "Calcium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ca(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ca(total) observation"
            },
            "observedProperty": {
                "id": "Ca(total) qualifier",
                "label": {
                    "en": "Qualifier for each Ca(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cd": {
            "type": "Parameter",
            "description": {
                "en": "Cadmium"
            },
            "observedProperty": {
                "id": "Cd",
                "label": {
                    "en": "Cadmium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cd qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cd observation"
            },
            "observedProperty": {
                "id": "Cd qualifier",
                "label": {
                    "en": "Qualifier for each Cd observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cd(total)": {
            "type": "Parameter",
            "description": {
                "en": "Cadmium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Cd(total)",
                "label": {
                    "en": "Cadmium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cd(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cd(total) observation"
            },
            "observedProperty": {
                "id": "Cd(total) qualifier",
                "label": {
                    "en": "Qualifier for each Cd(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CF": {
            "type": "Parameter",
            "description": {
                "en": "Conductivity, field"
            },
            "observedProperty": {
                "id": "CF",
                "label": {
                    "en": "Conductivity, field"
                }
            },
            "unit": {
                "symbol": "uS/cm",
                "label": {
                    "en": "microsiemens per centimeter"
                }
            }
        },
        "CF qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CF observation"
            },
            "observedProperty": {
                "id": "CF qualifier",
                "label": {
                    "en": "Qualifier for each CF observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CFC11": {
            "type": "Parameter",
            "description": {
                "en": "Chlorofluorocarbon-11 avg age"
            },
            "observedProperty": {
                "id": "CFC11",
                "label": {
                    "en": "Chlorofluorocarbon-11 avg age"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "CFC11 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CFC11 observation"
            },
            "observedProperty": {
                "id": "CFC11 qualifier",
                "label": {
                    "en": "Qualifier for each CFC11 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CFC113": {
            "type": "Parameter",
            "description": {
                "en": "Chlorofluorocarbon-113 avg age"
            },
            "observedProperty": {
                "id": "CFC113",
                "label": {
                    "en": "Chlorofluorocarbon-113 avg age"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "CFC113 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CFC113 observation"
            },
            "observedProperty": {
                "id": "CFC113 qualifier",
                "label": {
                    "en": "Qualifier for each CFC113 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CFC113_12": {
            "type": "Parameter",
            "description": {
                "en": "Chlorofluorocarbon-113/12 avg RATIO age"
            },
            "observedProperty": {
                "id": "CFC113_12",
                "label": {
                    "en": "Chlorofluorocarbon-113/12 avg RATIO age"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "CFC113_12 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CFC113_12 observation"
            },
            "observedProperty": {
                "id": "CFC113_12 qualifier",
                "label": {
                    "en": "Qualifier for each CFC113_12 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CFC12": {
            "type": "Parameter",
            "description": {
                "en": "Chlorofluorocarbon-12 avg age"
            },
            "observedProperty": {
                "id": "CFC12",
                "label": {
                    "en": "Chlorofluorocarbon-12 avg age"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "CFC12 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CFC12 observation"
            },
            "observedProperty": {
                "id": "CFC12 qualifier",
                "label": {
                    "en": "Qualifier for each CFC12 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cl": {
            "type": "Parameter",
            "description": {
                "en": "Chloride"
            },
            "observedProperty": {
                "id": "Cl",
                "label": {
                    "en": "Chloride"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cl qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cl observation"
            },
            "observedProperty": {
                "id": "Cl qualifier",
                "label": {
                    "en": "Qualifier for each Cl observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CN6": {
            "type": "Parameter",
            "description": {
                "en": "Cyanide"
            },
            "observedProperty": {
                "id": "CN6",
                "label": {
                    "en": "Cyanide"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "CN6 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CN6 observation"
            },
            "observedProperty": {
                "id": "CN6 qualifier",
                "label": {
                    "en": "Qualifier for each CN6 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Co": {
            "type": "Parameter",
            "description": {
                "en": "Cobalt"
            },
            "observedProperty": {
                "id": "Co",
                "label": {
                    "en": "Cobalt"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Co qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Co observation"
            },
            "observedProperty": {
                "id": "Co qualifier",
                "label": {
                    "en": "Qualifier for each Co observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Co(total)": {
            "type": "Parameter",
            "description": {
                "en": "Cobalt, total, unfiltered"
            },
            "observedProperty": {
                "id": "Co(total)",
                "label": {
                    "en": "Cobalt, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Co(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Co(total) observation"
            },
            "observedProperty": {
                "id": "Co(total) qualifier",
                "label": {
                    "en": "Qualifier for each Co(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CO3": {
            "type": "Parameter",
            "description": {
                "en": "Carbonate"
            },
            "observedProperty": {
                "id": "CO3",
                "label": {
                    "en": "Carbonate"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "CO3 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CO3 observation"
            },
            "observedProperty": {
                "id": "CO3 qualifier",
                "label": {
                    "en": "Qualifier for each CO3 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "CONDLAB": {
            "type": "Parameter",
            "description": {
                "en": "Conductivity, laboratory (µS)"
            },
            "observedProperty": {
                "id": "CONDLAB",
                "label": {
                    "en": "Conductivity, laboratory (µS)"
                }
            },
            "unit": {
                "symbol": "uS/cm",
                "label": {
                    "en": "microsiemens per centimeter"
                }
            }
        },
        "CONDLAB qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each CONDLAB observation"
            },
            "observedProperty": {
                "id": "CONDLAB qualifier",
                "label": {
                    "en": "Qualifier for each CONDLAB observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cr": {
            "type": "Parameter",
            "description": {
                "en": "Chromium"
            },
            "observedProperty": {
                "id": "Cr",
                "label": {
                    "en": "Chromium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cr qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cr observation"
            },
            "observedProperty": {
                "id": "Cr qualifier",
                "label": {
                    "en": "Qualifier for each Cr observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cr(total)": {
            "type": "Parameter",
            "description": {
                "en": "Chromium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Cr(total)",
                "label": {
                    "en": "Chromium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cr(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cr(total) observation"
            },
            "observedProperty": {
                "id": "Cr(total) qualifier",
                "label": {
                    "en": "Qualifier for each Cr(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cu": {
            "type": "Parameter",
            "description": {
                "en": "Copper"
            },
            "observedProperty": {
                "id": "Cu",
                "label": {
                    "en": "Copper"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cu qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cu observation"
            },
            "observedProperty": {
                "id": "Cu qualifier",
                "label": {
                    "en": "Qualifier for each Cu observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Cu(total)": {
            "type": "Parameter",
            "description": {
                "en": "Copper, total, unfiltered"
            },
            "observedProperty": {
                "id": "Cu(total)",
                "label": {
                    "en": "Copper, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Cu(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Cu(total) observation"
            },
            "observedProperty": {
                "id": "Cu(total) qualifier",
                "label": {
                    "en": "Qualifier for each Cu(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "d13C-DIC": {
            "type": "Parameter",
            "description": {
                "en": "delta C13 of dissolved inorganic carbon"
            },
            "observedProperty": {
                "id": "d13C-DIC",
                "label": {
                    "en": "delta C13 of dissolved inorganic carbon"
                }
            },
            "unit": {
                "symbol": "per mil",
                "label": {
                    "en": "per mil (o/oo) or parts per thousand"
                }
            }
        },
        "d13C-DIC qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each d13C-DIC observation"
            },
            "observedProperty": {
                "id": "d13C-DIC qualifier",
                "label": {
                    "en": "Qualifier for each d13C-DIC observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "d18O-SO4": {
            "type": "Parameter",
            "description": {
                "en": "delta O18 sulfate"
            },
            "observedProperty": {
                "id": "d18O-SO4",
                "label": {
                    "en": "delta O18 sulfate"
                }
            },
            "unit": {
                "symbol": "per mil",
                "label": {
                    "en": "per mil (o/oo) or parts per thousand"
                }
            }
        },
        "d18O-SO4 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each d18O-SO4 observation"
            },
            "observedProperty": {
                "id": "d18O-SO4 qualifier",
                "label": {
                    "en": "Qualifier for each d18O-SO4 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "d34S-SO4": {
            "type": "Parameter",
            "description": {
                "en": "Sulfate 34 isotope ratio"
            },
            "observedProperty": {
                "id": "d34S-SO4",
                "label": {
                    "en": "Sulfate 34 isotope ratio"
                }
            },
            "unit": {
                "symbol": "per mil",
                "label": {
                    "en": "per mil (o/oo) or parts per thousand"
                }
            }
        },
        "d34S-SO4 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each d34S-SO4 observation"
            },
            "observedProperty": {
                "id": "d34S-SO4 qualifier",
                "label": {
                    "en": "Qualifier for each d34S-SO4 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "DO": {
            "type": "Parameter",
            "description": {
                "en": "Dissolved Oxygen, field"
            },
            "observedProperty": {
                "id": "DO",
                "label": {
                    "en": "Dissolved Oxygen, field"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "DO qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each DO observation"
            },
            "observedProperty": {
                "id": "DO qualifier",
                "label": {
                    "en": "Qualifier for each DO observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "DOC": {
            "type": "Parameter",
            "description": {
                "en": "Dissolved organic carbon"
            },
            "observedProperty": {
                "id": "DOC",
                "label": {
                    "en": "Dissolved organic carbon"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "DOC qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each DOC observation"
            },
            "observedProperty": {
                "id": "DOC qualifier",
                "label": {
                    "en": "Qualifier for each DOC observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "ERT": {
            "type": "Parameter",
            "description": {
                "en": "Estimated recharge temperature"
            },
            "observedProperty": {
                "id": "ERT",
                "label": {
                    "en": "Estimated recharge temperature"
                }
            },
            "unit": {
                "symbol": "deg C",
                "label": {
                    "en": "degrees Celsius"
                }
            }
        },
        "ERT qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each ERT observation"
            },
            "observedProperty": {
                "id": "ERT qualifier",
                "label": {
                    "en": "Qualifier for each ERT observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "F": {
            "type": "Parameter",
            "description": {
                "en": "Fluoride"
            },
            "observedProperty": {
                "id": "F",
                "label": {
                    "en": "Fluoride"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "F qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each F observation"
            },
            "observedProperty": {
                "id": "F qualifier",
                "label": {
                    "en": "Qualifier for each F observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Fe": {
            "type": "Parameter",
            "description": {
                "en": "Iron"
            },
            "observedProperty": {
                "id": "Fe",
                "label": {
                    "en": "Iron"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Fe qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Fe observation"
            },
            "observedProperty": {
                "id": "Fe qualifier",
                "label": {
                    "en": "Qualifier for each Fe observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Fe(total)": {
            "type": "Parameter",
            "description": {
                "en": "Iron, total, unfiltered"
            },
            "observedProperty": {
                "id": "Fe(total)",
                "label": {
                    "en": "Iron, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Fe(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Fe(total) observation"
            },
            "observedProperty": {
                "id": "Fe(total) qualifier",
                "label": {
                    "en": "Qualifier for each Fe(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "GA": {
            "type": "Parameter",
            "description": {
                "en": "Gross Alpha"
            },
            "observedProperty": {
                "id": "GA",
                "label": {
                    "en": "Gross Alpha"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "GA qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each GA observation"
            },
            "observedProperty": {
                "id": "GA qualifier",
                "label": {
                    "en": "Qualifier for each GA observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "GB": {
            "type": "Parameter",
            "description": {
                "en": "Gross Beta"
            },
            "observedProperty": {
                "id": "GB",
                "label": {
                    "en": "Gross Beta"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "GB qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each GB observation"
            },
            "observedProperty": {
                "id": "GB qualifier",
                "label": {
                    "en": "Qualifier for each GB observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "H2r": {
            "type": "Parameter",
            "description": {
                "en": "Deuterium:Hydrogen ratio"
            },
            "observedProperty": {
                "id": "H2r",
                "label": {
                    "en": "Deuterium:Hydrogen ratio"
                }
            },
            "unit": {
                "symbol": "per mil",
                "label": {
                    "en": "per mil (o/oo) or parts per thousand"
                }
            }
        },
        "H2r qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each H2r observation"
            },
            "observedProperty": {
                "id": "H2r qualifier",
                "label": {
                    "en": "Qualifier for each H2r observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "H2S": {
            "type": "Parameter",
            "description": {
                "en": "Hydrogen sulfide"
            },
            "observedProperty": {
                "id": "H2S",
                "label": {
                    "en": "Hydrogen sulfide"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "H2S qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each H2S observation"
            },
            "observedProperty": {
                "id": "H2S qualifier",
                "label": {
                    "en": "Qualifier for each H2S observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "HCO3": {
            "type": "Parameter",
            "description": {
                "en": "Bicarbonate"
            },
            "observedProperty": {
                "id": "HCO3",
                "label": {
                    "en": "Bicarbonate"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "HCO3 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each HCO3 observation"
            },
            "observedProperty": {
                "id": "HCO3 qualifier",
                "label": {
                    "en": "Qualifier for each HCO3 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Hg": {
            "type": "Parameter",
            "description": {
                "en": "Mercury"
            },
            "observedProperty": {
                "id": "Hg",
                "label": {
                    "en": "Mercury"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Hg qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Hg observation"
            },
            "observedProperty": {
                "id": "Hg qualifier",
                "label": {
                    "en": "Qualifier for each Hg observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Hg(total)": {
            "type": "Parameter",
            "description": {
                "en": "Mercury, total, unfiltered"
            },
            "observedProperty": {
                "id": "Hg(total)",
                "label": {
                    "en": "Mercury, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Hg(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Hg(total) observation"
            },
            "observedProperty": {
                "id": "Hg(total) qualifier",
                "label": {
                    "en": "Qualifier for each Hg(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "HRD": {
            "type": "Parameter",
            "description": {
                "en": "Hardness (CaCO3)"
            },
            "observedProperty": {
                "id": "HRD",
                "label": {
                    "en": "Hardness (CaCO3)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "HRD qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each HRD observation"
            },
            "observedProperty": {
                "id": "HRD qualifier",
                "label": {
                    "en": "Qualifier for each HRD observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "IONBAL": {
            "type": "Parameter",
            "description": {
                "en": "Ion Balance"
            },
            "observedProperty": {
                "id": "IONBAL",
                "label": {
                    "en": "Ion Balance"
                }
            },
            "unit": {
                "symbol": "%Diff",
                "label": {
                    "en": "percent difference"
                }
            }
        },
        "IONBAL qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each IONBAL observation"
            },
            "observedProperty": {
                "id": "IONBAL qualifier",
                "label": {
                    "en": "Qualifier for each IONBAL observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "K": {
            "type": "Parameter",
            "description": {
                "en": "Potassium"
            },
            "observedProperty": {
                "id": "K",
                "label": {
                    "en": "Potassium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "K qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each K observation"
            },
            "observedProperty": {
                "id": "K qualifier",
                "label": {
                    "en": "Qualifier for each K observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "K(total)": {
            "type": "Parameter",
            "description": {
                "en": "Potassium, total, unfiltered"
            },
            "observedProperty": {
                "id": "K(total)",
                "label": {
                    "en": "Potassium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "K(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each K(total) observation"
            },
            "observedProperty": {
                "id": "K(total) qualifier",
                "label": {
                    "en": "Qualifier for each K(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Li": {
            "type": "Parameter",
            "description": {
                "en": "Lithium"
            },
            "observedProperty": {
                "id": "Li",
                "label": {
                    "en": "Lithium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Li qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Li observation"
            },
            "observedProperty": {
                "id": "Li qualifier",
                "label": {
                    "en": "Qualifier for each Li observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Li(total)": {
            "type": "Parameter",
            "description": {
                "en": "Lithium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Li(total)",
                "label": {
                    "en": "Lithium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Li(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Li(total) observation"
            },
            "observedProperty": {
                "id": "Li(total) qualifier",
                "label": {
                    "en": "Qualifier for each Li(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Mg": {
            "type": "Parameter",
            "description": {
                "en": "Magnesium"
            },
            "observedProperty": {
                "id": "Mg",
                "label": {
                    "en": "Magnesium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Mg qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Mg observation"
            },
            "observedProperty": {
                "id": "Mg qualifier",
                "label": {
                    "en": "Qualifier for each Mg observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Mg(total)": {
            "type": "Parameter",
            "description": {
                "en": "Magnesium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Mg(total)",
                "label": {
                    "en": "Magnesium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Mg(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Mg(total) observation"
            },
            "observedProperty": {
                "id": "Mg(total) qualifier",
                "label": {
                    "en": "Qualifier for each Mg(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Mn": {
            "type": "Parameter",
            "description": {
                "en": "Manganese"
            },
            "observedProperty": {
                "id": "Mn",
                "label": {
                    "en": "Manganese"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Mn qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Mn observation"
            },
            "observedProperty": {
                "id": "Mn qualifier",
                "label": {
                    "en": "Qualifier for each Mn observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Mn(total)": {
            "type": "Parameter",
            "description": {
                "en": "Manganese, total, unfiltered"
            },
            "observedProperty": {
                "id": "Mn(total)",
                "label": {
                    "en": "Manganese, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Mn(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Mn(total) observation"
            },
            "observedProperty": {
                "id": "Mn(total) qualifier",
                "label": {
                    "en": "Qualifier for each Mn(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Mo": {
            "type": "Parameter",
            "description": {
                "en": "Molybdenum"
            },
            "observedProperty": {
                "id": "Mo",
                "label": {
                    "en": "Molybdenum"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Mo qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Mo observation"
            },
            "observedProperty": {
                "id": "Mo qualifier",
                "label": {
                    "en": "Qualifier for each Mo observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Mo(total)": {
            "type": "Parameter",
            "description": {
                "en": "Molybdenum, total, unfiltered"
            },
            "observedProperty": {
                "id": "Mo(total)",
                "label": {
                    "en": "Molybdenum, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Mo(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Mo(total) observation"
            },
            "observedProperty": {
                "id": "Mo(total) qualifier",
                "label": {
                    "en": "Qualifier for each Mo(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Na": {
            "type": "Parameter",
            "description": {
                "en": "Sodium"
            },
            "observedProperty": {
                "id": "Na",
                "label": {
                    "en": "Sodium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Na qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Na observation"
            },
            "observedProperty": {
                "id": "Na qualifier",
                "label": {
                    "en": "Qualifier for each Na observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Na(total)": {
            "type": "Parameter",
            "description": {
                "en": "Sodium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Na(total)",
                "label": {
                    "en": "Sodium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Na(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Na(total) observation"
            },
            "observedProperty": {
                "id": "Na(total) qualifier",
                "label": {
                    "en": "Qualifier for each Na(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Na+K": {
            "type": "Parameter",
            "description": {
                "en": "Sodium and Potassium combined"
            },
            "observedProperty": {
                "id": "Na+K",
                "label": {
                    "en": "Sodium and Potassium combined"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Na+K qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Na+K observation"
            },
            "observedProperty": {
                "id": "Na+K qualifier",
                "label": {
                    "en": "Qualifier for each Na+K observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NH3": {
            "type": "Parameter",
            "description": {
                "en": "Ammonia"
            },
            "observedProperty": {
                "id": "NH3",
                "label": {
                    "en": "Ammonia"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NH3 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NH3 observation"
            },
            "observedProperty": {
                "id": "NH3 qualifier",
                "label": {
                    "en": "Qualifier for each NH3 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NH4": {
            "type": "Parameter",
            "description": {
                "en": "Ammonium"
            },
            "observedProperty": {
                "id": "NH4",
                "label": {
                    "en": "Ammonium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NH4 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NH4 observation"
            },
            "observedProperty": {
                "id": "NH4 qualifier",
                "label": {
                    "en": "Qualifier for each NH4 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ni": {
            "type": "Parameter",
            "description": {
                "en": "Nickel"
            },
            "observedProperty": {
                "id": "Ni",
                "label": {
                    "en": "Nickel"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ni qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ni observation"
            },
            "observedProperty": {
                "id": "Ni qualifier",
                "label": {
                    "en": "Qualifier for each Ni observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ni(total)": {
            "type": "Parameter",
            "description": {
                "en": "Nickel, total, unfiltered"
            },
            "observedProperty": {
                "id": "Ni(total)",
                "label": {
                    "en": "Nickel, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ni(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ni(total) observation"
            },
            "observedProperty": {
                "id": "Ni(total) qualifier",
                "label": {
                    "en": "Qualifier for each Ni(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NO2": {
            "type": "Parameter",
            "description": {
                "en": "Nitrite (as NO2)"
            },
            "observedProperty": {
                "id": "NO2",
                "label": {
                    "en": "Nitrite (as NO2)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NO2 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NO2 observation"
            },
            "observedProperty": {
                "id": "NO2 qualifier",
                "label": {
                    "en": "Qualifier for each NO2 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NO2(N)": {
            "type": "Parameter",
            "description": {
                "en": "Nitrite (as N)"
            },
            "observedProperty": {
                "id": "NO2(N)",
                "label": {
                    "en": "Nitrite (as N)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NO2(N) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NO2(N) observation"
            },
            "observedProperty": {
                "id": "NO2(N) qualifier",
                "label": {
                    "en": "Qualifier for each NO2(N) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NO3": {
            "type": "Parameter",
            "description": {
                "en": "Nitrate (as NO3)"
            },
            "observedProperty": {
                "id": "NO3",
                "label": {
                    "en": "Nitrate (as NO3)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NO3 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NO3 observation"
            },
            "observedProperty": {
                "id": "NO3 qualifier",
                "label": {
                    "en": "Qualifier for each NO3 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NO3(N)": {
            "type": "Parameter",
            "description": {
                "en": "Nitrate (as N)"
            },
            "observedProperty": {
                "id": "NO3(N)",
                "label": {
                    "en": "Nitrate (as N)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NO3(N) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NO3(N) observation"
            },
            "observedProperty": {
                "id": "NO3(N) qualifier",
                "label": {
                    "en": "Qualifier for each NO3(N) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "NO3+NO2(N)": {
            "type": "Parameter",
            "description": {
                "en": "Nitrate and Nitrite (as N)"
            },
            "observedProperty": {
                "id": "NO3(N)",
                "label": {
                    "en": "Nitrate and Nitrite (as N)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "NO3+NO2(N) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each NO3+NO2(N) observation"
            },
            "observedProperty": {
                "id": "NO3+NO2(N) qualifier",
                "label": {
                    "en": "Qualifier for each NO3+NO2(N) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "O18r": {
            "type": "Parameter",
            "description": {
                "en": "18O:16O ratio"
            },
            "observedProperty": {
                "id": "O18r",
                "label": {
                    "en": "18O:16O ratio"
                }
            },
            "unit": {
                "symbol": "per mil",
                "label": {
                    "en": "per mil (o/oo) or parts per thousand"
                }
            }
        },
        "O18r qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each O18r observation"
            },
            "observedProperty": {
                "id": "O18r qualifier",
                "label": {
                    "en": "Qualifier for each O18r observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "OH": {
            "type": "Parameter",
            "description": {
                "en": "Alkalinity as OH-"
            },
            "observedProperty": {
                "id": "OH",
                "label": {
                    "en": "Alkalinity as OH-"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "OH qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each OH observation"
            },
            "observedProperty": {
                "id": "OH qualifier",
                "label": {
                    "en": "Qualifier for each OH observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "ORP": {
            "type": "Parameter",
            "description": {
                "en": "Oxidation-Reduction Potential"
            },
            "observedProperty": {
                "id": "ORP",
                "label": {
                    "en": "Oxidation-Reduction Potential"
                }
            },
            "unit": {
                "symbol": "mV",
                "label": {
                    "en": "millivolts"
                }
            }
        },
        "ORP qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each ORP observation"
            },
            "observedProperty": {
                "id": "ORP qualifier",
                "label": {
                    "en": "Qualifier for each ORP observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Pb": {
            "type": "Parameter",
            "description": {
                "en": "Lead"
            },
            "observedProperty": {
                "id": "Pb",
                "label": {
                    "en": "Lead"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Pb qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Pb observation"
            },
            "observedProperty": {
                "id": "Pb qualifier",
                "label": {
                    "en": "Qualifier for each Pb observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Pb(total)": {
            "type": "Parameter",
            "description": {
                "en": "Lead, total, unfiltered"
            },
            "observedProperty": {
                "id": "Pb(total)",
                "label": {
                    "en": "Lead, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Pb(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Pb(total) observation"
            },
            "observedProperty": {
                "id": "Pb(total) qualifier",
                "label": {
                    "en": "Qualifier for each Pb(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "pHf": {
            "type": "Parameter",
            "description": {
                "en": "pH, field"
            },
            "observedProperty": {
                "id": "pHf",
                "label": {
                    "en": "pH, field"
                }
            },
            "unit": {
                "symbol": "pH",
                "label": {
                    "en": "pH units"
                }
            }
        },
        "pHf qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each pHf observation"
            },
            "observedProperty": {
                "id": "pHf qualifier",
                "label": {
                    "en": "Qualifier for each pHf observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "pHL": {
            "type": "Parameter",
            "description": {
                "en": "pH,laboratory"
            },
            "observedProperty": {
                "id": "pHL",
                "label": {
                    "en": "pH,laboratory"
                }
            },
            "unit": {
                "symbol": "pH",
                "label": {
                    "en": "pH units"
                }
            }
        },
        "pHL qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each pHL observation"
            },
            "observedProperty": {
                "id": "pHL qualifier",
                "label": {
                    "en": "Qualifier for each pHL observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "PO4": {
            "type": "Parameter",
            "description": {
                "en": "Phosphate"
            },
            "observedProperty": {
                "id": "PO4",
                "label": {
                    "en": "Phosphate"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "PO4 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each PO4 observation"
            },
            "observedProperty": {
                "id": "PO4 qualifier",
                "label": {
                    "en": "Qualifier for each PO4 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ra226": {
            "type": "Parameter",
            "description": {
                "en": "Radium 226"
            },
            "observedProperty": {
                "id": "Ra226",
                "label": {
                    "en": "Radium 226"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "Ra226 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ra226 observation"
            },
            "observedProperty": {
                "id": "Ra226 qualifier",
                "label": {
                    "en": "Qualifier for each Ra226 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ra228": {
            "type": "Parameter",
            "description": {
                "en": "Radium 228"
            },
            "observedProperty": {
                "id": "Ra228",
                "label": {
                    "en": "Radium 228"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "Ra228 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ra228 observation"
            },
            "observedProperty": {
                "id": "Ra228 qualifier",
                "label": {
                    "en": "Qualifier for each Ra228 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Rn": {
            "type": "Parameter",
            "description": {
                "en": "Radon"
            },
            "observedProperty": {
                "id": "Rn",
                "label": {
                    "en": "Radon"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "Rn qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Rn observation"
            },
            "observedProperty": {
                "id": "Rn qualifier",
                "label": {
                    "en": "Qualifier for each Rn observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sb": {
            "type": "Parameter",
            "description": {
                "en": "Antimony"
            },
            "observedProperty": {
                "id": "Sb",
                "label": {
                    "en": "Antimony"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Sb qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sb observation"
            },
            "observedProperty": {
                "id": "Sb qualifier",
                "label": {
                    "en": "Qualifier for each Sb observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sb(total)": {
            "type": "Parameter",
            "description": {
                "en": "Antimony, total, unfiltered"
            },
            "observedProperty": {
                "id": "Sb(total)",
                "label": {
                    "en": "Antimony, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Sb(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sb(total) observation"
            },
            "observedProperty": {
                "id": "Sb(total) qualifier",
                "label": {
                    "en": "Qualifier for each Sb(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Se": {
            "type": "Parameter",
            "description": {
                "en": "Selenium"
            },
            "observedProperty": {
                "id": "Se",
                "label": {
                    "en": "Selenium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Se qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Se observation"
            },
            "observedProperty": {
                "id": "Se qualifier",
                "label": {
                    "en": "Qualifier for each Se observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Se(total)": {
            "type": "Parameter",
            "description": {
                "en": "Selenium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Se(total)",
                "label": {
                    "en": "Selenium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Se(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Se(total) observation"
            },
            "observedProperty": {
                "id": "Se(total) qualifier",
                "label": {
                    "en": "Qualifier for each Se(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sf6": {
            "type": "Parameter",
            "description": {
                "en": "Sulfur hexafluoride"
            },
            "observedProperty": {
                "id": "Sf6",
                "label": {
                    "en": "Sulfur hexafluoride"
                }
            },
            "unit": {
                "symbol": "yrs",
                "label": {
                    "en": "years"
                }
            }
        },
        "Sf6 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sf6 observation"
            },
            "observedProperty": {
                "id": "Sf6 qualifier",
                "label": {
                    "en": "Qualifier for each Sf6 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Si": {
            "type": "Parameter",
            "description": {
                "en": "Silicon"
            },
            "observedProperty": {
                "id": "Si",
                "label": {
                    "en": "Silicon"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Si qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Si observation"
            },
            "observedProperty": {
                "id": "Si qualifier",
                "label": {
                    "en": "Qualifier for each Si observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Si(total)": {
            "type": "Parameter",
            "description": {
                "en": "Silicon, total, unfiltered"
            },
            "observedProperty": {
                "id": "Si(total)",
                "label": {
                    "en": "Silicon, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Si(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Si(total) observation"
            },
            "observedProperty": {
                "id": "Si(total) qualifier",
                "label": {
                    "en": "Qualifier for each Si(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "SiO2": {
            "type": "Parameter",
            "description": {
                "en": "Silica"
            },
            "observedProperty": {
                "id": "SiO2",
                "label": {
                    "en": "Silica"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "SiO2 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each SiO2 observation"
            },
            "observedProperty": {
                "id": "SiO2 qualifier",
                "label": {
                    "en": "Qualifier for each SiO2 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sn": {
            "type": "Parameter",
            "description": {
                "en": "Tin"
            },
            "observedProperty": {
                "id": "Sn",
                "label": {
                    "en": "Tin"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Sn qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sn observation"
            },
            "observedProperty": {
                "id": "Sn qualifier",
                "label": {
                    "en": "Qualifier for each Sn observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sn(total)": {
            "type": "Parameter",
            "description": {
                "en": "Tin, total, unfiltered"
            },
            "observedProperty": {
                "id": "Sn(total)",
                "label": {
                    "en": "Tin, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Sn(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sn(total) observation"
            },
            "observedProperty": {
                "id": "Sn(total) qualifier",
                "label": {
                    "en": "Qualifier for each Sn(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "SO4": {
            "type": "Parameter",
            "description": {
                "en": "Sulfate"
            },
            "observedProperty": {
                "id": "SO4",
                "label": {
                    "en": "Sulfate"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "SO4 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each SO4 observation"
            },
            "observedProperty": {
                "id": "SO4 qualifier",
                "label": {
                    "en": "Qualifier for each SO4 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sr": {
            "type": "Parameter",
            "description": {
                "en": "Strontium"
            },
            "observedProperty": {
                "id": "Sr",
                "label": {
                    "en": "Strontium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Sr qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sr observation"
            },
            "observedProperty": {
                "id": "Sr qualifier",
                "label": {
                    "en": "Qualifier for each Sr observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sr(total)": {
            "type": "Parameter",
            "description": {
                "en": "Strontium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Sr(total)",
                "label": {
                    "en": "Strontium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Sr(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sr(total) observation"
            },
            "observedProperty": {
                "id": "Sr(total) qualifier",
                "label": {
                    "en": "Qualifier for each Sr(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sr87:Sr86": {
            "type": "Parameter",
            "description": {
                "en": "Strontium 87:86 ratio"
            },
            "observedProperty": {
                "id": "Sr87:Sr86",
                "label": {
                    "en": "Strontium 87:86 ratio"
                }
            }
        },
        "Sr87:Sr86 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sr87:Sr86 observation"
            },
            "observedProperty": {
                "id": "Sr87:Sr86 qualifier",
                "label": {
                    "en": "Qualifier for each Sr87:Sr86 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Sr90": {
            "type": "Parameter",
            "description": {
                "en": "Strontium 90"
            },
            "observedProperty": {
                "id": "Sr90",
                "label": {
                    "en": "Strontium 90"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "Sr90 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Sr90 observation"
            },
            "observedProperty": {
                "id": "Sr90 qualifier",
                "label": {
                    "en": "Qualifier for each Sr90 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "T": {
            "type": "Parameter",
            "description": {
                "en": "Temperature, field"
            },
            "observedProperty": {
                "id": "T",
                "label": {
                    "en": "Temperature, field"
                }
            },
            "unit": {
                "symbol": "°C",
                "label": {
                    "en": "degrees Celsius"
                }
            }
        },
        "T qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each T observation"
            },
            "observedProperty": {
                "id": "T qualifier",
                "label": {
                    "en": "Qualifier for each T observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "TAn": {
            "type": "Parameter",
            "description": {
                "en": "Total Anions"
            },
            "observedProperty": {
                "id": "TAn",
                "label": {
                    "en": "Total Anions"
                }
            },
            "unit": {
                "symbol": "epm",
                "label": {
                    "en": "equivalents per milliliter"
                }
            }
        },
        "TAn qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each TAn observation"
            },
            "observedProperty": {
                "id": "TAn qualifier",
                "label": {
                    "en": "Qualifier for each TAn observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "TCat": {
            "type": "Parameter",
            "description": {
                "en": "Total Cations"
            },
            "observedProperty": {
                "id": "TCat",
                "label": {
                    "en": "Total Cations"
                }
            },
            "unit": {
                "symbol": "epm",
                "label": {
                    "en": "equivalents per milliliter"
                }
            }
        },
        "TCat qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each TCat observation"
            },
            "observedProperty": {
                "id": "TCat qualifier",
                "label": {
                    "en": "Qualifier for each TCat observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "TDS": {
            "type": "Parameter",
            "description": {
                "en": "Total Dissolved Solids"
            },
            "observedProperty": {
                "id": "TDS",
                "label": {
                    "en": "Total Dissolved Solids"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "TDS qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each TDS observation"
            },
            "observedProperty": {
                "id": "TDS qualifier",
                "label": {
                    "en": "Qualifier for each TDS observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Th": {
            "type": "Parameter",
            "description": {
                "en": "Thorium"
            },
            "observedProperty": {
                "id": "Th",
                "label": {
                    "en": "Thorium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Th qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Th observation"
            },
            "observedProperty": {
                "id": "Th qualifier",
                "label": {
                    "en": "Qualifier for each Th observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Th(total)": {
            "type": "Parameter",
            "description": {
                "en": "Thorium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Th(total)",
                "label": {
                    "en": "Thorium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Th(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Th(total) observation"
            },
            "observedProperty": {
                "id": "Th(total) qualifier",
                "label": {
                    "en": "Qualifier for each Th(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ti": {
            "type": "Parameter",
            "description": {
                "en": "Titanium"
            },
            "observedProperty": {
                "id": "Ti",
                "label": {
                    "en": "Titanium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ti qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ti observation"
            },
            "observedProperty": {
                "id": "Ti qualifier",
                "label": {
                    "en": "Qualifier for each Ti observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Ti(total)": {
            "type": "Parameter",
            "description": {
                "en": "Titanium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Ti(total)",
                "label": {
                    "en": "Titanium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Ti(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Ti(total) observation"
            },
            "observedProperty": {
                "id": "Ti(total) qualifier",
                "label": {
                    "en": "Qualifier for each Ti(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "TKN": {
            "type": "Parameter",
            "description": {
                "en": "Total Kjeldahl nitrogen"
            },
            "observedProperty": {
                "id": "TKN",
                "label": {
                    "en": "Total Kjeldahl nitrogen"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "TKN qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each TKN observation"
            },
            "observedProperty": {
                "id": "TKN qualifier",
                "label": {
                    "en": "Qualifier for each TKN observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Tl": {
            "type": "Parameter",
            "description": {
                "en": "Thallium"
            },
            "observedProperty": {
                "id": "Tl",
                "label": {
                    "en": "Thallium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Tl qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Tl observation"
            },
            "observedProperty": {
                "id": "Tl qualifier",
                "label": {
                    "en": "Qualifier for each Tl observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Tl(total)": {
            "type": "Parameter",
            "description": {
                "en": "Thallium, total, unfiltered"
            },
            "observedProperty": {
                "id": "Tl(total)",
                "label": {
                    "en": "Thallium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Tl(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Tl(total) observation"
            },
            "observedProperty": {
                "id": "Tl(total) qualifier",
                "label": {
                    "en": "Qualifier for each Tl(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "TN": {
            "type": "Parameter",
            "description": {
                "en": "Total nitrogen"
            },
            "observedProperty": {
                "id": "TN",
                "label": {
                    "en": "Total nitrogen"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "TN qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each TN observation"
            },
            "observedProperty": {
                "id": "TN qualifier",
                "label": {
                    "en": "Qualifier for each TN observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "TOC": {
            "type": "Parameter",
            "description": {
                "en": "Total organic carbon"
            },
            "observedProperty": {
                "id": "TOC",
                "label": {
                    "en": "Total organic carbon"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "TOC qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each TOC observation"
            },
            "observedProperty": {
                "id": "TOC qualifier",
                "label": {
                    "en": "Qualifier for each TOC observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U": {
            "type": "Parameter",
            "description": {
                "en": "Uranium (total, by ICP-MS)"
            },
            "observedProperty": {
                "id": "U",
                "label": {
                    "en": "Uranium (total, by ICP-MS)"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "U qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U observation"
            },
            "observedProperty": {
                "id": "U qualifier",
                "label": {
                    "en": "Qualifier for each U observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U(total)": {
            "type": "Parameter",
            "description": {
                "en": "Uranium, total, unfiltered"
            },
            "observedProperty": {
                "id": "U(total)",
                "label": {
                    "en": "Uranium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "U(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U(total) observation"
            },
            "observedProperty": {
                "id": "U(total) qualifier",
                "label": {
                    "en": "Qualifier for each U(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U233": {
            "type": "Parameter",
            "description": {
                "en": "Uranium 233"
            },
            "observedProperty": {
                "id": "U233",
                "label": {
                    "en": "Uranium 233"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "U233 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U233 observation"
            },
            "observedProperty": {
                "id": "U233 qualifier",
                "label": {
                    "en": "Qualifier for each U233 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U233-234": {
            "type": "Parameter",
            "description": {
                "en": "Uranium 233-234"
            },
            "observedProperty": {
                "id": "U233-234",
                "label": {
                    "en": "Uranium 233-234"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "U233-234 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U233-234 observation"
            },
            "observedProperty": {
                "id": "U233-234 qualifier",
                "label": {
                    "en": "Qualifier for each U233-234 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U235": {
            "type": "Parameter",
            "description": {
                "en": "Uranium 235"
            },
            "observedProperty": {
                "id": "U235",
                "label": {
                    "en": "Uranium 235"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "U235 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U235 observation"
            },
            "observedProperty": {
                "id": "U235 qualifier",
                "label": {
                    "en": "Qualifier for each U235 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U235-236": {
            "type": "Parameter",
            "description": {
                "en": "Uranium 235-236"
            },
            "observedProperty": {
                "id": "U235-236",
                "label": {
                    "en": "Uranium 235-236"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "U235-236 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U235-236 observation"
            },
            "observedProperty": {
                "id": "U235-236 qualifier",
                "label": {
                    "en": "Qualifier for each U235-236 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "U238": {
            "type": "Parameter",
            "description": {
                "en": "Uranium 238"
            },
            "observedProperty": {
                "id": "U238",
                "label": {
                    "en": "Uranium 238"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "U238 qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each U238 observation"
            },
            "observedProperty": {
                "id": "U238 qualifier",
                "label": {
                    "en": "Qualifier for each U238 observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Uc": {
            "type": "Parameter",
            "description": {
                "en": "Uranium (combined)"
            },
            "observedProperty": {
                "id": "Uc",
                "label": {
                    "en": "Uranium (combined)"
                }
            },
            "unit": {
                "symbol": "pCi/L",
                "label": {
                    "en": "picocuries per liter"
                }
            }
        },
        "Uc qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Uc observation"
            },
            "observedProperty": {
                "id": "Uc qualifier",
                "label": {
                    "en": "Qualifier for each Uc observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "V": {
            "type": "Parameter",
            "description": {
                "en": "Vanadium"
            },
            "observedProperty": {
                "id": "V",
                "label": {
                    "en": "Vanadium"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "V qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each V observation"
            },
            "observedProperty": {
                "id": "V qualifier",
                "label": {
                    "en": "Qualifier for each V observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "V(total)": {
            "type": "Parameter",
            "description": {
                "en": "Vanadium, total, unfiltered"
            },
            "observedProperty": {
                "id": "V(total)",
                "label": {
                    "en": "Vanadium, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "V(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each V(total) observation"
            },
            "observedProperty": {
                "id": "V(total) qualifier",
                "label": {
                    "en": "Qualifier for each V(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Zn": {
            "type": "Parameter",
            "description": {
                "en": "Zinc"
            },
            "observedProperty": {
                "id": "Zn",
                "label": {
                    "en": "Zinc"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Zn qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Zn observation"
            },
            "observedProperty": {
                "id": "Zn qualifier",
                "label": {
                    "en": "Qualifier for each Zn observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        },
        "Zn(total)": {
            "type": "Parameter",
            "description": {
                "en": "Zinc, total, unfiltered"
            },
            "observedProperty": {
                "id": "Zn(total)",
                "label": {
                    "en": "Zinc, total, unfiltered"
                }
            },
            "unit": {
                "symbol": "mg/L",
                "label": {
                    "en": "milligrams per liter"
                }
            }
        },
        "Zn(total) qualifier": {
            "type": "Parameter",
            "description": {
                "en": "Qualifier for each Zn(total) observation"
            },
            "observedProperty": {
                "id": "Zn(total) qualifier",
                "label": {
                    "en": "Qualifier for each Zn(total) observation"
                },
                "categories": [
                    {
                        "id": "Non-detect, below the detection limit",
                        "label": {
                            "en": "Non-detect, below the detection limit"
                        }
                    },
                    {
                        "id": "Greater than the reported value",
                        "label": {
                            "en": "Greater than the reported value"
                        }
                    },
                    {
                        "id": "Not analyzed on this date",
                        "label": {
                            "en": "Not analyzed on this date"
                        }
                    }
                ]
            }
        }
    },
    "coverages": [
        {
            "type": "Coverage",
            "id": id,
            "domain": {
                "type": "Domain",
                "domainType": "PointSeries",
                "axes": {
                    "x": {
                        "values": [longitude]
                    },
                    "y": {
                        "values": [latitude]
                    },
                    "t": {
                        "values": [value 1 datetime, value 2 datetime, ..., value n datetime]
                    }
                },
                "referencing": [
                    {
                        "coordinates": ["x", "y"],
                        "system": {
                            "type": "GeographicCRS",
                            "id": "http://www.opengis.net/def/crs/OGC/1.3/CRS84"
                        }
                    },
                    {
                        "coordinates": ["t"],
                        "system": {
                            "type": "TemporalRS",
                            "calendar": "Gregorian"
                        }
                    }
                ]
            },
            "ranges": {
                "3H": {
                    "type": "NdArray",
                    "dataType": "float",
                    "axisNames": ["t"],
                    "shape": [n],
                    "values": [3H value 1, 3H value 2, ..., 3H value n]
                },
                "3H qualifier": {
                    "type": "NdArray",
                    "dataType": "string",
                    "axisNames": ["t"],
                    "shape": [n],
                    "values": [3H value 1 qualifier, 3H value 2 qualifier, ..., 3H value n qualifier]
                },
                "3H:3He Age": {
                    "type": "NdArray",
                    "dataType": "float",
                    "axisNames": ["t"],
                    "shape": [n],
                    "values": [3H:3He Age value 1, 3H:3He Age value 2, ..., 3H:3He Age value n]
                },
                "3H:3He Age qualifier": {
                    "type": "NdArray",
                    "dataType": "string",
                    "axisNames": ["t"],
                    "shape": [n],
                    "values": [3H:3He Age value 1 qualifier, 3H:3He Age value 2 qualifier, ..., 3H:3He Age value n qualifier]
                },
                ...,
                "Zn(total)": {
                    "type": "NdArray",
                    "dataType": "float",
                    "axisNames": ["t"],
                    "shape": [n],
                    "values": [Zn(total) value 1, Zn(total) value 2, ..., Zn(total) value n]
                },
                "Zn(total) qualifier": {
                    "type": "NdArray",
                    "dataType": "string",
                    "axisNames": ["t"],
                    "shape": [n],
                    "values": [Zn(total) value 1 qualifier, Zn(total) value 2 qualifier, ..., Zn(total) value n qualifier]
                }
            }
        },
        ...
    ]
}
```

where

| **Field** | **Type** | **Description** |
| --- | --- | --- |
| `coverages[].id` | `str` | Relates the coverage back to the feature's (well's) `id` where it is measured. Note that `id` is a `str` for coverages but an `int` for features |
| `coverages[].domain.axes.x.values` | `list[float]` | Longitude of the well. There is only one item in the list. |
| `coverages[].domain.axes.y.values` | `list[float]` | Latitude of the well. There is only one item in the list. |
| `coverages[].domain.axes.t.values` | `list[str]` | ISO 8601 date strings for each element in each range |
| `coverages[].ranges["<parameter>"].shape` | `list[int]` | `[n]`, where n is the number of observations in the coverage for a given parameter. Null values are counted. |
| `coverages[].ranges["<parameter>"].values` | `list[float \| null]` | observations for a given parameter |
| `coverages[].ranges["<parameter> qualifier"].shape` | `list[int]` | `[n]`, where n is the number of qualifiers in the coverage for a given parameter. Null values are counted. |
| `coverages[].ranges["<parameter> qualifier"].values` | `list[str \| null]` | qualifiers for each observation for a given parameter. Null values are counted. |

# Notes

- Because CoverageCollections have a different range per parameter, and both an analyte and its qualifier are unique parameters with regards to OGC EDR standards, requesting one or the other doesn't give the user a full picture. Both must be requested to fully understand an analyte. To adhere to OGC EDR standards it was decided that `?parameter-name=analyte` will *not* return the `analyte qualifier` time series. The user *must* request `?parameter-name=analyte,analyte qualifier` to get both the measurements and any/all associated qualifiers.

## Endpoints

Paths are relative to the base path, `/ogcapi/collections/water_chemistry`. Required parameters are in **bold**.

| **Method** | **Path** | **Query parameters** | **Response type** | **Use** |
| --- | --- | --- | --- | --- |
| GET | `/` | `f` | JSON (collection metadata) | Describe the collection: title, description, spatial/temporal extent, the parameters it serves (`parameter_names`), and the query types it supports (`data_queries`). |
| GET | `/locations` | `datetime`, `parameter-name`, `bbox`, `f` | GeoJSON `FeatureCollection` (see [Sites](#sites)) | List every well that has at least one reading matching the filters. With no parameters, returns every well in the collection. |
| GET | `/locations/{locId}` | `datetime`, `parameter-name`, `f` | CoverageJSON `CoverageCollection` (see [Time series](#time-series)) | Get the time series for one well. `locId` is the feature `id` from `/locations`. With no `datetime`, returns the well's entire record. |
| GET | `/position` | **`coords`**, `datetime`, `parameter-name`, `f` | CoverageJSON `CoverageCollection` | Get time series for wells whose location intersects the `coords` WKT geometry. A `Point` must match a well's coordinates exactly, so prefer `/locations/{locId}` for a single well. |
| GET | `/area` | **`coords`**, `datetime`, `parameter-name`, `f` | CoverageJSON `CoverageCollection` | Get time series for every well inside the `coords` WKT `Polygon`. `coords` is a required query parameter.|
| GET | `/cube` | **`bbox`**, `datetime`, `parameter-name`, `f` | CoverageJSON `CoverageCollection` | Get time series for every well inside the `bbox`. `bbox` is a required query parameter. |

Parameter behaviour:

- `datetime`: an ISO 8601 instant or interval; `..` leaves an end open (e.g. `2020-01-01/..`). Applies to the sample collection date.
- `parameter-name`: comma-separated. `<analyte>` and `<analyte> qualifier` are separate parameters, so naming only one omits the other's range.
  - Every reading carries the `<analyte> qualifier` parameter, even when no qualifier was recorded. An observation always has an associated qualifier, which may or may not be `null`. If an observation is `null` it must have a non-null qualifier. So `parameter-name=<analyte> qualifier` on its own matches every reading: `/locations` lists every well, not only wells with a recorded qualifier, and a well's qualifier range may be entirely `null`.
  - The `t` axis holds only the dates on which at least one requested analyte was analyzed. With one analyte requested, dates it was not analyzed on are left out entirely. With several requested, a date that has a reading for any of them appears, and each requested analyte that has readings at the well in the requested interval, but none on that date, gets a `null` value with the qualifier `Not analyzed on this date` (see [Not analyzed on this date](#not-analyzed-on-this-date)). A requested analyte with no reading at the well anywhere in the requested interval is omitted: it has no range, and no entry in `parameters` unless another well in the response has readings for it.
- `bbox` is a comma-separated list of the following values: `minx`, `miny`, `maxx`, `maxy`. They are defined via longitude and latitude in WGS84 (EPSG:4326).
- `coords`: WKT using longitude latitude pairs in WGS84 (EPSG:4326). Use `POINT` or `MULTIPOINT` for `/position`, or `POLYGON` or `MULTIPOLYGON` for `/area`.
- `f`: `json` (default for clients) or `html`.

Not supported:

- `/radius`, `/trajectory`, `/corridor` and `/items` return `400 Unsupported query type`.
- `/instances` returns an empty list
- `z` and `crs` are accepted, and so is `limit` on `/locations`, but they are ignored. There is no pagination.

Responses:

- `200`: data found.
- `204 No Content`: the coverage queries (`/locations/{locId}`, `/position`, `/area`, `/cube`) matched no readings.
- `400`: invalid parameter, e.g. missing `coords` or `bbox`, malformed WKT.
- `413`: request too large (planned; see [How to use API](#how-to-use-api)).

## ogc_water_chemistry view

- Add `unit_symbol_column` and `unit_label_column` so that the symbols and labels for each `observedProperty` can differ. See [EDR Formation/Construction](#edr-formationconstruction) for more details.
- Each row will account for an observation at the same day/time. That means that each row will have the observation's value and its associated qualifier.
- Coerce `Symbol` field to the qualifier categories in the view.
- `NMA_FieldParameters` has the parameter `Q`, which is flow. That will be removed from this collection.

## EDR Formation/Construction

- The `observedProperty` units have varying `symbol`s and `label`s, so the EDR provider and dictionaries will need to be updated to account for this. Each `parameter_column` dictionary should have a `unit_symbol_column` and `unit_label_column`. This will then get read in by the provider. For this change...
  - Update the dictionaries
  - Update the StationEDRProvider
  - Update `ogc_manual_waterlevels` and `ogc_internal_manual_waterlevels` views
  - Update `ogc_water_chemistry` and `ogc_internal_water_chemistry` views
  - Update the tests
- If an analyte is not reported on a date because no one did an analysis for it, the analyte's observation will be `None` and its associated qualifier for that date will be `Not analyzed on this date`. See [Not analyzed on this date](#not-analyzed-on-this-date).
- Update the lexicon to have all qualifier messages: `Non-detect, below the detection limit`, `Greater than the reported value`, `Not analyzed on this date`

### Not analyzed on this date

`Not analyzed on this date` is filled in by the EDR provider; it is never stored. It is decided per date at a well, not per sample:

- The `t` axis has one entry per collection date at the well. Samples from the same well collected on the same date share that entry.
- An analyte is "not analyzed" on a date only when *no* sample from that well on that date has a reading for it. If two samples share a date and only one of them was analyzed for Ca, Ca has its value on that date, not `Not analyzed on this date`.
- If more than one sample from the same well and date reports the same analyte, one reading is published (the provider keeps the first by id and logs the rest).
- The qualifier fills gaps only between the analytes in the response. A date appears on the `t` axis only if at least one *requested* analyte was analyzed on it, so `?parameter-name=Mg,Mg qualifier` returns only the dates Mg was analyzed on, with no `Not analyzed on this date` entries. Requesting several analytes, or none (all of them), is what brings the filled-in entries into the response.
- The qualifier fills gaps *inside* an analyte's range; it never creates a range. An analyte appears in a well's coverage only if that well has at least one reading for it in the requested interval (after `datetime` and the other filters). Otherwise the analyte is omitted from that coverage rather than published as all `null`s with `Not analyzed on this date`. If a well has no reading for any requested analyte in the interval, the coverage query returns `204 No Content`.

## Lexicon
- Add the qualifier categories to the lexicon.

## EDR Collections Rules/Docs

See [docs/edr-collections.md](edr-collections.md) for EDR and provider rules, such as how the provider handles parameters with more than one unit.

# How to use API

The following steps will be taken to integrate this collection with WeaverAPI. These steps can be used by other consumers, too. If other consumers need the information live they may want to follow other strategies than retrieving time series data one-well-at-a-time. That is, however, up to the different consumers:

1. Query `/locations` to get a FeatureCollection of all locations that report all parameters. Use `?parameter-name=<analyte>,<analyte> qualifier` to restrict to a particular analyte and its qualifier.
2. Query `/locations/{locId}`, one at a time, to get the associated analytes and their qualifiers as a CoverageCollection. Use `?parameter-name=<analyte>,<analyte> qualifier` to restrict to a particular analyte and its qualifier.
    - To conform with other FeatureCollections the `id` for every feature is an `int`, but to conform with [CoverageJSON standards](https://schemas.opengis.net/covjson/1.0/coveragejson.json) `locId` will need to be passed as a `str`. 
    - WeaverAPI is not concerned about timing it works on a schedule during off-hours (i.e. at night). The queries, data collection, and harmonization are no longer done live via the CLI.

If a `413` error is encountered then WeaverAPI will need to add query parameters to either step 1 or 2 to decrease the amount of data being returned. In either step we can use the `datetime` query parameter to get fewer records at once; in this case we need to make sure that we *always* get data from the beginning of records up to the present day. Instead of a `datetime` query parameter for step 1, though, WeaverAPI can tile New Mexico to retrieve all of the locations using the `bbox` query parameter.


# Outstanding questions

- **DECIDED**: Use `Not analyzed on this date`. (Was `Not analyzed in this sample` until "not analyzed" was decided per date, below.)
  - **Original question**: Is the qualifier `No analysis done for this parameter at this day/time` sufficient and descriptive enough?
- **DECIDED**: "Not analyzed" is decided per date at a well, not per sample. Samples collected on the same date share one `t` entry.
  - **Original question**: Two samples from one well can share a collection date. Should `Not analyzed` mean no sample on that date had the analyte, or that a particular sample lacked it? The latter would need one `t` entry per sample, repeating dates.
- **DECIDED**: With `?parameter-name=`, the `t` axis holds only dates on which a requested analyte was analyzed. `Not analyzed on this date` fills gaps between the requested analytes only.
  - **Original question**: Rows are filtered before the `t` axis is built, so `?parameter-name=Mg,Mg qualifier` drops the dates Mg was not analyzed on rather than filling them. Should the axis be built from all of the well's samples instead, so filtered and unfiltered responses agree?
- **DECIDED**: Use `Not analyzed on this date`.
  - **Original question**: Because the qualifiers are categorical, the "no analysis done at this day/time" message should remain vague enough to apply to each parameter. Since the message will be in each parameter's qualifier series, it should be easily applied to that specific parameter. Should, however, it say `No analysis done at this day/time` since the qualifier itself is a parameter? Or would that be confusing?
- **DECIDED**: Keep using `groundwater level reason`.
  - **Original question**: Since we are naming the qualifier here `parameter qualifier` should we update the manual waterlevels view to rename `groundwater level reason` to `groundwater level below ground surface qualifier`?
- **DECIDED**: Keep `ogc_water_chemistry` as the name and don't change `ogc_manual_waterlevels`.
  - **Original question**: Should the view be called `ogc_waterchemistry` or `ogc_water_chemistry`? Similarly, should the view for manual water levels be `ogc_manual_waterlevels` or `ogc_manual_water_levels`?
- **DECIDED**: Use the following qualifier categories: `Non-detect, below the detection limit`, `Greater than the reported value`, `Not analyzed on this date`.
  - **Original question**: Are the qualifier categories good? What does "greater than" mean? Is that also a Non-detect? It's a "Symbol" in `NMA_MinorandTraceChemistry`.
- **DECIDED**: Use `Non-detect, below the detection limit`.
  - **Original question**: Should `Non-detect. Less than the MDL or MRL.` remain the non-detect qualifier? It's unclear if it's less than MDL or MRL from the existing data, which is why I included both in the qualifier message.
- What does the `M` "Symbol" mean? Also in `NMA_MinorandTraceChemistry`.
- **DECIDED**: Include data from `NMA_Radionuclides` and `NMA_FieldParameters`.
  - **Original question**: Is the data coming from `NMA_MajorChemistry` and `NMA_MinorandTraceChemistry` only? Or are we also going to include radionucliides and field parameters? (Should those be separate collections?)
- **DECIDED**: Use `NMA_Chemistry_SampleInfo.CollectionDate` for the independent axis.
  - **Original question**: Is the datetime axis from `NMA_ChemistrySampleInfo.CollectionDate`? Or is it the analysis date? If the former then the `datetime` axis will just become a `date` axis (I assume).
- **DECIDED**: Name the unit `per mil`
  - **Original question**: Should the unit `pm` be written explicitly as `per mil` in the `symbol` field/key so that it doesn't get confused for `picometers`? 
- **DECIDED**: The view should exclude `null` values without an associatead qualifier.
  - **Original question**: Should the view exclude `null` values without an associated `Symbol` (ie qualifier)?
- **DECIDED**: Publish the value in the DB, assuming it's less than the detection limit.
  - **Original question**: Should non-detects be `None` or the value in the DB, assuming that value is the MDL or MRL?