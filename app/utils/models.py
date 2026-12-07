from typing import Annotated

from pydantic import AnyUrl, BaseModel, BeforeValidator, ConfigDict, UrlConstraints

from .utils_models import app_version


class LongHttpUrl(AnyUrl):
    """HttpUrl without its 2083 character cap, which caused HTTP 500s on long queries"""
    _constraints = UrlConstraints(max_length=13000, allowed_schemes=['http', 'https'])


class GeoJsonGeometry(BaseModel):
    """GeoJSON Feature Geometry""" 
    type: str
    coordinates: list


class GeoJsonFeature(BaseModel): 
    """GeoJSON Feature"""
    type: str = 'Feature'
    id: Annotated[str, BeforeValidator(str)] | None = None
    properties: dict
    geometry: GeoJsonGeometry | None = None


class GeoJsonFeatureCollection(BaseModel):
    """GeoJSON Feature Collection""" 
    type: str = 'FeatureCollection'
    features: list[GeoJsonFeature]


class Error(BaseModel): 
    """JSON:API spec for returning errors"""
    code: Annotated[str, BeforeValidator(str)]
    title: str = None
    detail: str = None


class Links(BaseModel, validate_assignment=True): 
    """JSON:API spec for returning URLs"""
    self: LongHttpUrl = None
    next: LongHttpUrl = None


class Meta(BaseModel, validate_assignment=True): 
    """Additional information generated for the user"""
    databridge_api_version: str = app_version
    service: str = None
    service_url: LongHttpUrl = None
    service_available_query_parameters: list[str] = None
    record_count: int = None
    records_total: int = None

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | dict[str, "JsonValue"] | list["JsonValue"]

class ReturnJson(BaseModel, validate_assignment=True): 
    """JSON:API spec for returning GeoJSON feature collections or arbitrary JSON values"""
    data: GeoJsonFeatureCollection | JsonValue = None # Either data or errors should be returned
    errors: list[Error] = None
    links: Links = None
    meta: Meta = None


class TableField(BaseModel):
    name: str
    type: str

    model_config = ConfigDict(extra="allow")


class TableSchema(BaseModel):
    fields: list[TableField]
    ago_layer: str | None = None
    valid_fields: list[str] = []
    geom_column: str | None = None
    timestamp_fields: list[str] = []

    model_config = ConfigDict(extra="allow")