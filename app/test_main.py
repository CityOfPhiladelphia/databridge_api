import datetime as dt
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from .main import app
from .public import public_prefix
from .utils.utils import api_manager
from .utils.utils_tests import generate_ago_token

# Response validation handled by pydantic on API server itself
# Still have to coerce FastAPI default validation errors to JSON:API spec
GOOD_TABLES = [
    "dor_parcel",  # Public, geometric, AGO & Carto. Large enough to crash this API.
    "ppd_complaints",  # Public, non-geometric, AGO & Carto,
]
PRIVATE_TABLE = "city_locations_point"  # Private, geometric, AGO only


@pytest.fixture(scope="module")
def client() -> Generator[TestClient]:
    """Initiate the FastAPI Test Clinet

    Yields:
        TestClient: FastAPI Test Client
    """
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def token() -> str:
    """Get a private token for accessing private AGO datasets

    Returns:
        str: AGO private token
    """
    response_json = generate_ago_token()
    token = response_json["token"]
    return token


################################################################################
# Valid Parameter Tests #
################################################################################

@pytest.mark.parametrize("table", GOOD_TABLES)
def test_individual_schemas(client: TestClient, table: str):
    """Test that the `/schemas` pathway works as intended and the necessary tables are found"""
    response = client.get("/schemas", params={"table": table})
    assert response.status_code == 200
    data = response.json()
    assert table in data['schema']


def test_all_schemas(client: TestClient):
    """Test that the `/schemas` pathway works as intended"""
    response = client.get("/schemas")
    assert response.status_code == 200
    data = response.json()
    for table in GOOD_TABLES:
        assert table in data['schemas']


def test_docs(client: TestClient):
    response = client.get(f'{public_prefix}/docs')
    assert response.status_code == 200


def test_docs_redirect(client: TestClient):
    response = client.get(f'{public_prefix}/')
    assert response.status_code == 200


def test_redoc(client: TestClient):
    response = client.get(f'{public_prefix}/redoc')
    assert response.status_code == 200


@pytest.mark.parametrize("table", GOOD_TABLES)
@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid(client: TestClient, service: str, table: str):
    """Test that each service works"""
    params = {"table": table, "service": service, "max_age": 0}
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code == 200
    assert rv["links"]["self"] == response.url
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv['data']['type'] == 'FeatureCollection'
    assert rv['data']['features'][0]['type'] == 'Feature'
    assert rv['meta']['databridge_api_version']
    assert rv['meta']['service_url']


@pytest.mark.parametrize("count_only", [True, False])
@pytest.mark.parametrize("service", ["ago"]) # Keeping this as a parameter for easier ID'ing which tests use which APIs
def test_valid_private(client: TestClient, token: str, service: str, count_only: bool):
    """Test that a token passed in can access AGO private data"""
    table = PRIVATE_TABLE
    params = {
        "table": table,
        "limit": 5,
        "count_only": count_only,
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code <= 500

    headers = {"Authorization": f"Bearer {token}"}
    response = client.get(f"{public_prefix}/get", params=params, headers=headers)
    rv = response.json()
    assert response.status_code == 200
    assert rv["links"]["self"] == response.url
    assert "********" in rv["meta"]["service_url"]
    assert rv["meta"]["databridge_api_version"]
    if 'records_total' in rv['meta']:
        assert rv["meta"]["records_total"] > 0, f"Service {service} found zero features in table {table}"
    elif 'record_count' in rv['meta']:
        assert rv["meta"]["record_count"] > 0, f"Service {service} found zero features in table {table}"


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_fields(client: TestClient, service: str):
    """Test that the `fields` parameter returns only those fields"""
    table = GOOD_TABLES[0]
    params = {
        "table": table,
        "limit": 2,
        "fields": "objectid,mapreg,addr_std,orig_date,pin",
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 200
    rv = response.json()
    assert rv["meta"]["databridge_api_version"]
    data = rv["data"]
    for feature in data["features"]:
        assert set(feature["properties"].keys()) == set(params["fields"].split(","))
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_fields2(client: TestClient, service: str):
    params = {
        "table": GOOD_TABLES[0],
        "limit": 2,
        "fields": "mapreg,addr_std,orig_date,pin",
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 200
    rv = response.json()
    assert rv["meta"]["databridge_api_version"]
    data = rv["data"]
    for feature in data["features"]:
        assert set(feature["properties"].keys()) == set(params["fields"].split(","))


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_where(client: TestClient, service: str):
    """Test that the `where` parameter works"""
    table = GOOD_TABLES[1]
    params = {
        "table": table,
        "where": "objectid <= 2",
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code == 200
    assert rv["meta"]["record_count"] == 2
    assert len(rv["data"]["features"]) == 2
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_where_parenthesization(client: TestClient, service: str):
    """Test that the `where` clause given by the next url and joined with an SQL
    AND doesn't decouple any existing WHERE clause, i.e. because SQL `AND` binds
    more tightly than `OR`"""
    LIMIT = 2
    table = GOOD_TABLES[1]
    params = {
        "table": table,
        "where": "objectid >= 1 OR objectid >= 3",
        "limit": LIMIT,
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code == 200
    next_url = rv["links"]["next"]
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv["meta"]["databridge_api_version"]

    response2 = client.get(next_url)
    rv2 = response2.json()
    rv2_first_objectid = int(rv2["data"]["features"][0]["id"])
    assert rv2_first_objectid >= LIMIT
    assert rv2["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv2["meta"]["databridge_api_version"]


@pytest.mark.parametrize("table", [GOOD_TABLES[0]])
@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_limit_next(client: TestClient, service: str, table: str):
    """Test that the `limit` parameter works and that the `next` url works"""
    LIMIT = 2
    params = {"table": table, "limit": LIMIT, "service": service, "max_age": 0}
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code == 200
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
    data = rv["data"]
    ids = [feature["id"] for feature in data["features"]]
    max_id = max(ids)
    assert rv["meta"]["record_count"] == LIMIT
    assert len(rv["data"]["features"]) == LIMIT
    assert rv["meta"]["databridge_api_version"]

    next_url = rv["links"]["next"]
    response2 = client.get(next_url)
    assert response2.status_code == 200
    rv2 = response2.json()
    assert rv2["data"]["features"], f'Service {service} found zero features in table {table}'
    data2 = rv2["data"]
    ids2 = [feature["id"] for feature in data2["features"]]
    assert rv2["meta"]["record_count"] == LIMIT
    assert len(rv2["data"]["features"]) == LIMIT
    assert rv2["meta"]["databridge_api_version"]
    for id2 in ids2:
        assert id2 > max_id


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_count_only(client: TestClient, service: str):
    """Test that the `count_only` parameter works"""
    table = GOOD_TABLES[1]
    params = {
        "table": table,
        "fields": "whatever,whatever",  # Should have no effect
        "limit": 3,  # Should have no effect
        "count_only": "true",
        "where": "objectid <= 5",
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 200
    rv = response.json()
    assert rv["meta"]["records_total"] == 5
    assert rv["meta"]["databridge_api_version"]
    assert rv['meta']['service_url']


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_srid(client: TestClient, service: str):
    """Test that the `srid` parameter works"""
    table = GOOD_TABLES[0]
    params = {
        "table": table,
        "limit": 2,
        "out_sr": 4326,
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code == 200
    data = rv["data"]
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv["meta"]["databridge_api_version"]

    params["out_sr"] = 2272
    response2 = client.get(f"{public_prefix}/get", params=params)
    rv2 = response2.json()
    assert response2.status_code == 200
    data2 = rv2["data"]
    assert data != data2
    assert rv2["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv2["meta"]["databridge_api_version"]


@pytest.mark.parametrize("fields", ["*", "addr_std"])
@pytest.mark.parametrize("service", ["ago", "carto", "databridge"])
def test_valid_sql(client: TestClient, service: str, fields: str):
    """Test that the `sql` parameter works for Carto & Databridge and that it
    fails correctly for AGO when requesting all fields and when not requesting objectid"""
    table = GOOD_TABLES[0]
    params = {
        "table": "ANSTHES",  # Should have no effect
        "fields": "whatever,whatever",  # Should have no effect
        "limit": 3,  # Should have no effect
        "sql": f"SELECT {fields} FROM {table} LIMIT 5",
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    if service == 'ago':
        assert response.status_code >= 400 and response.status_code < 500
        assert rv["meta"]["databridge_api_version"]
    else:
        assert response.status_code == 200
        rv = response.json()
        assert rv["meta"]["record_count"] == 5
        assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
        assert "next" not in rv["links"]
        assert rv['data']['type'] == 'FeatureCollection'
        assert rv['data']['features'][0]['type'] == 'Feature'
        assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", ["carto", "databridge"])
def test_valid_sql_too_large_for_carto(client: TestClient, service: str):
    """Test that the `sql` parameter works will error if the amount of data requested
    is too large to handle but smaller than a timeout"""
    params = {
        "sql": f"SELECT * FROM {GOOD_TABLES[0]} LIMIT 1001",
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 413
    rv = response.json()
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("table", GOOD_TABLES)
@pytest.mark.parametrize("service", [None])
def test_valid_no_service(client: TestClient, table: str, service: None):
    """Test that the API works if no `service` is provided"""
    params = {"table": table, "limit": 1, "max_age": 0}
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 200
    rv = response.json()
    assert rv["data"]["features"], f'Service {service} found zero features in table {table}'
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_valid_timeout(client: TestClient, service: str):
    """Test that the API timeout parameter returns the correct error code"""
    params = {
        "table": GOOD_TABLES[0],
        "timeout": 0.001,
        "service": service,
        "max_age": 0,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 408
    rv = response.json()
    assert rv["meta"]["databridge_api_version"]


def test_valid_but_long(client: TestClient): 
    """Tests that a valid URL that encodes to a length greater than the Pydantic 
    typical 2,083 character limit will work. The practical URL length limit is 
    now somewhere above 13,000 but the downstream APIs tend to have problems beyond 
    that. 
    """    
    params = {
        "sql": r"select * from opa_properties_public_pde where pwd_parcel_id IN('3615','4647','8996','10990','11996','13374','16551','24755','26937','29460','30820','31062','31246','35299','35973','38150','38183','38271','39475','39955','42225','48112','48683','52732','57430','59671','60347','61057','63947','65388','71481','72624','80836','84733','86943','90488','93090','95405','105885','110374','115830','116851','128337','129450','133330','133857','134542','135977','138102','147453','160815','165311','166784','170524','170613','171879','172718','173868','174504','175663','177995','178662','182017','184457','186519','196432','198001','198022','208014','210255','211435','213198','216291','216962','219685','222944','227808','236196','244019','250133','250270','255659','259001','259435','259947','263792','267901','270668','273187','273426','274525','275795','276122','279065','285078','285095','287662','289536','291652','293294','294441','301775','307563','308591','311140','315080','316925','317220','317800','318309','321352','321932','325249','328875','329177','329823','331387','335969','340439','348537','348732','349788','353410','355927','360075','362542','364363','364472','370556','378116','387794','387960','389095','389396','392868','395794','401310','401510','402069','405848','407438','411046','412487','415628','416013','417601','419122','420498','421657','422680','424492','425443','426201','427378','429482','429653','440454','442771','446512','449041','450167','457296','460178','467035','468785','468950','472922','474456','477595','478123','479203','486554','487416','489191','490718','492143','492475','496939','504781','510153','511439','533402','536122','542179') ORDER BY address_std ASC"
    } # URL Length Checks Happen After Url-Encoding
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code == 200

@pytest.mark.parametrize("service", ["ago", "carto", "databridge"])
def test_valid_xy(client: TestClient, service: str):
    """Test that the `x` and `y` parameters work on Databridge and that it
    fails correctly for AGO and Carto"""
    params = {
        "table": GOOD_TABLES[0], 
        "service": service, 
        "x": -75.172317, # City Hall, which should have exactly one DOR parcel at this spot
        "y": 39.954804,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    if service in ("ago", "carto"):
        assert response.status_code >= 400 and response.status_code < 500
        assert rv["meta"]["databridge_api_version"]
    else:
        assert response.status_code == 200
        rv = response.json()
        assert rv["meta"]["record_count"] == 1
        assert len(rv['data']['features']) == 1
        assert "next" not in rv["links"]
        assert rv["data"]["type"] == "FeatureCollection"
        assert rv["data"]["features"][0]["type"] == "Feature"
        assert rv["meta"]["databridge_api_version"]


def test_function_no_param(client: TestClient): 
    """Test that the endpoint works allowing the user to specify a function"""
    name = GOOD_TABLES[1]
    response = client.post(f"{public_prefix}/function", params={'name': name})
    assert response.status_code == 200
    rv = response.json()
    assert "next" not in rv["links"]
    assert rv['data']
    assert rv["meta"]["databridge_api_version"]


def test_function_params(client: TestClient): 
    """Test that the endpoint works allowing the user to specify a function with 
    parameters"""
    name = GOOD_TABLES[0]
    data = {"out_sr": 2272}
    response = client.post(f"{public_prefix}/function", params={'name': name}, json=data)
    assert response.status_code == 200
    rv = response.json()
    assert "next" not in rv["links"]
    assert rv['data']
    assert rv["meta"]["databridge_api_version"]


def test_function_once_more(client: TestClient): 
    """Test that the endpoint works allowing the user to specify a function with 
    parameters"""
    name = 'get_master_map_index'
    data = {
        "p_xmin": -75.16541554761184,
        "p_ymin": 39.948759052521254,
        "p_xmax": -75.16447258611564,
        "p_ymax": 39.949397037942916,
    }
    response = client.post(f"{public_prefix}/function", params={'name': name}, json=data)
    assert response.status_code == 200
    rv = response.json()
    assert "next" not in rv["links"]
    assert rv['data']
    assert rv["meta"]["databridge_api_version"]



@pytest.mark.skip("""Skipping this test because naive timestamps are being handled 
differently in AGO, Carto, and PostgREST, leading to discrepancies. These need to 
be resolved in the individual Databridge source tables. Examples: 
    1. li.appeals.createddate is timezone-naive in Databridge
        * AGO maintains as timezone-naive
        * Carto converts to UTC
        * Databridge-Public converts to UTC
    2. citygeo.public_cases_fc.requested_datetime is timezone-aware UTC in Databridge (PostgreSQL only holds data in UTC)
        * AGO stripts timezone info, coercing to timezone-naive
        * Carto correctly maintains UTC
        * Databridge-Public correctly maintains UTC
""")
def test_valid_harmonized_timestamps(client: TestClient):
    """Test that the data returned from the downstream APIs has the same ISO-8601
    formatted timestamp values"""
    timestamp_dict = {
        "inactdate": None,
        "orig_date": None,
    }
    for service in api_manager.map_str_to_api:
        params = {
            "table": GOOD_TABLES[0],
            "fields": ",".join(timestamp_dict.keys()),
            "service": service,
            "max_age": 0,
            "limit": 1
        }
        response = client.get(f"{public_prefix}/get", params=params)
        assert response.status_code == 200
        rv = response.json()
        assert rv["meta"]["databridge_api_version"]
        for field, value in rv['data']['features'][0]['properties'].items():
            if field in timestamp_dict and value:
                assert dt.datetime.fromisoformat(value)
                if timestamp_dict[field]:
                    assert timestamp_dict[field] == value
                else:
                    timestamp_dict[field] = value


@pytest.mark.skip("""Skipping this test because these tables have differences
both in timestamp fields and in geometry fields that are unrelated to this API.
""")
@pytest.mark.parametrize("table", GOOD_TABLES)
def test_same_response(client: TestClient, table: str):
    """Test that the API timeout parameter returns the correct error code"""
    params = {"table": table, "limit": 1, "max_age": 0}
    ago_params = params | {"service": "ago"}
    carto_params = params | {"service": "carto"}
    ago_response = client.get(f"{public_prefix}/get", params=ago_params)
    carto_response = client.get(f"{public_prefix}/get", params=carto_params)
    assert ago_response.status_code == 200 and carto_response.status_code == 200
    ago_json = ago_response.json()
    ago_properties = ago_json["data"]["features"][0]['properties']
    carto_json = carto_response.json()
    carto_properties = carto_json["data"]["features"][0]['properties']
    base_output = {"d1_only": [], "different": [], "d2_only": []}
    comparison = {"d1_only": [], "different": [], "d2_only": []}
    comparison = compare_dicts(ago_properties, carto_properties, comparison)
    assert comparison == base_output

def compare_dicts(
    d1, d2, output: dict, prefix=""
):
    for key in d1:
        if key not in d2:
            output["d1_only"].append({f"d1.{prefix}{key}": d1[key]})
        elif d1[key] != d2[key]:
            output["different"].append(
                {f"d1.{prefix}{key}": d1[key], f"d2.{prefix}{key}": d2[key]}
            )
    for key in d2:
        if key not in d1:
            output["d2_only"].append({f"d2.{prefix}{key}": d1[key]})
    return output


################################################################################
# Invalid Parameter Tests #
################################################################################

# Note that the invalid parameter tests generally want a response code >= 400 and
# < 500 because any problem in the python code itself would return a 500 error code.
# The API should be well-enough designed that the user never receives
# "Internal Server Error" as that would leave them clueless as to what went wrong.

@pytest.mark.parametrize("service", [None])
def test_invalid_nothing(client: TestClient, service: None):
    """Test that the API fails if no `sql` or `table` parameters passed"""
    response = client.get(f"{public_prefix}/get")
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_nothing2(client: TestClient, service: str):
    """Test that the API fails if no `sql` or `table` parameters passed"""
    params = {"service": service}
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_table(client: TestClient, service: str):
    """Test that the API fails if an invalid `table` parameter is passed"""
    params = {"table": "bad_table", "service": service}
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_fields(client: TestClient, service: str):
    """Test that the API fails if an invalid `fields` parameter is passed"""
    # Note that AGO will run with it if the field is "1234" or "'text' AS example"
    params = {
        "table": GOOD_TABLES[0],
        "fields": "badfield",
        "service": service,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_where(client: TestClient, service: str):
    """Test that the API fails if an invalid `where` parameter is passed"""
    params = {
        "table": GOOD_TABLES[1],
        "where": "not_a_column <= 2",
        "service": service,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("limit", ["-1", "abc"])
@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_limit(client: TestClient, service: str, limit: str):
    """Test that the API fails if an invalid `limit` parameter is passed"""
    params = {
        "table": GOOD_TABLES[0],
        "limit": limit,
        "service": service,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert (
        response.status_code >= 400 and response.status_code <= 500
    )  # Carto returns a 500 error here
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_count_only(
    client: TestClient,
    service: str,
):
    """Test that the API fails if an invalid `count_only` table is passed"""
    params = {"table": "ASNTEHUSA", "count_only": "true", "service": service}
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_sql(client: TestClient, service: str):
    """Test that the API fails if invalid `sql` parameter is passed"""
    params = {"sql": "SELECT * FROM ANSTEHUSANTH", "service": service}
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_sql_ddl_insert(client: TestClient, service: str):
    """Test that the APIs fail if DDL (INSERT/UPDATE) statements are passed"""
    params = {
        "sql": "INSERT INTO PPD_COMPLAINTS (objectid) VALUES (0)",
        "service": service,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code <= 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_sql_ddl_update(client: TestClient, service: str):
    """Test that the APIs fail if DDL (INSERT/UPDATE) statements are passed"""
    params = {
        "sql": "UPDATE PPD_COMPLAINTS SET objectid = 0",
        "service": service,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code <= 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", [None])
def test_invalid_no_service(client: TestClient, service: None):
    """Test that the API fails if an invalid `table` parameter is passed and no
    `service` is selected"""
    params = {"table": "bad_table", "limit": 1}
    response = client.get(f"{public_prefix}/get", params=params)
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]


def test_otel_response_headers(client: TestClient):
    """Test that OpenTelemetry trace headers are included in responses and preserve
    incoming trace context"""
    response = client.get(f"{public_prefix}/api_priority")
    assert response.status_code == 200
    assert "traceparent" in response.headers
    assert "traceresponse" in response.headers

    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    parent_span_id = "00f067aa0ba902b7"
    incoming_headers = {
        "traceparent": f"00-{trace_id}-{parent_span_id}-01",
        "tracestate": "congo=t61rcWkgMzE,rojo=00f067aa0ba902b7",
        "baggage": "userId=alice",
    }
    response2 = client.get(f"{public_prefix}/api_priority", headers=incoming_headers)
    assert response2.status_code == 200
    assert response2.headers["traceparent"].startswith(f"00-{trace_id}-")
    assert not response2.headers["traceparent"].startswith(
        f"00-{trace_id}-{parent_span_id}"
    )
    assert response2.headers["tracestate"] == incoming_headers["tracestate"]
    assert response2.headers["baggage"] == incoming_headers["baggage"]
    assert response2.headers["traceresponse"] == response2.headers["traceparent"]

    # Also verify error responses include OpenTelemetry headers
    error_response = client.get(f"{public_prefix}/get", headers=incoming_headers)
    assert error_response.status_code == 400
    assert error_response.headers["traceparent"].startswith(f"00-{trace_id}-")
    assert error_response.headers["tracestate"] == incoming_headers["tracestate"]


def test_otel_parent_based_sampling(client: TestClient):
    """Test that spans are only exported when the incoming parent trace is sampled"""
    from opentelemetry import trace
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    exporter = InMemorySpanExporter()
    processor = SimpleSpanProcessor(exporter)
    tracer_provider = trace.get_tracer_provider()
    tracer_provider.add_span_processor(processor)

    try:
        # 1. No incoming traceparent -> not sampled / not exported
        exporter.clear()
        response = client.get(f"{public_prefix}/api_priority")
        assert response.status_code == 200
        assert exporter.get_finished_spans() == ()

        # 2. Unsampled incoming traceparent (flag 00) -> not sampled / not exported
        trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
        parent_span_id = "00f067aa0ba902b7"
        exporter.clear()
        response = client.get(
            f"{public_prefix}/api_priority",
            headers={"traceparent": f"00-{trace_id}-{parent_span_id}-00"},
        )
        assert response.status_code == 200
        assert exporter.get_finished_spans() == ()

        # 3. Sampled incoming traceparent (flag 01) -> sampled & exported
        exporter.clear()
        response = client.get(
            f"{public_prefix}/api_priority",
            headers={"traceparent": f"00-{trace_id}-{parent_span_id}-01"},
        )
        assert response.status_code == 200
        spans = exporter.get_finished_spans()
        assert len(spans) == 1
        assert f"{spans[0].context.trace_id:032x}" == trace_id
        assert f"{spans[0].parent.span_id:016x}" == parent_span_id
    finally:
        exporter.shutdown()


def test_otel_upstream_service_attribute():
    """Test that outgoing upstream URLs map to the expected peer.service attribute"""
    from types import SimpleNamespace
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )
    from opentelemetry.sdk.trace.sampling import ALWAYS_ON

    from .main import aiohttp_request_hook, get_upstream_service

    databridge_api = api_manager.map_str_to_api["databridge"]
    carto_api = api_manager.map_str_to_api["carto"]
    ago_api = api_manager.map_str_to_api["ago"]

    cases = [
        (f"{databridge_api.rpc_url}/dor_parcel?limit=1", "postgrest-public"),
        (f"{databridge_api.db_url}/dor_parcel", "postgrest-public"),
        (f"{databridge_api.sql_to_postgrest_url}?sql=SELECT+1", "sql-to-postgrest"),
        (f"{carto_api.base_url}?q=SELECT+1", "carto"),
        (f"{ago_api.organization_url}dor_parcel/FeatureServer/0/query", "ago"),
        ("https://example.com/other", None),
    ]

    exporter = InMemorySpanExporter()
    provider = TracerProvider(sampler=ALWAYS_ON)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer(__name__)

    for url, expected in cases:
        assert get_upstream_service(url) == expected
        exporter.clear()
        with tracer.start_as_current_span("GET") as span:
            aiohttp_request_hook(span, SimpleNamespace(url=url))
        spans = exporter.get_finished_spans()
        assert len(spans) == 1
        if expected is not None:
            assert spans[0].attributes.get("peer.service") == expected
        else:
            assert "peer.service" not in spans[0].attributes



@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_params(client: TestClient, service: str):
    """Test that passing an unused parameter will fail"""
    params = {
        "table": GOOD_TABLES[0],
        "limit": 1,
        "service": service,
        "bad_param": 'bad_param'
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code >= 400 and response.status_code < 500
    assert rv["meta"]["databridge_api_version"]


@pytest.mark.parametrize("service", api_manager.map_str_to_api.keys())
def test_invalid_xy(client: TestClient, service: str):
    """Test providing only one of `x` or `y` parameters fails"""
    params = {
        "table": GOOD_TABLES[0],
        "service": service,
        "x": -75.172317,  # City Hall, which should have exactly one DOR parcel at this spot
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code >= 400 and response.status_code < 500
    assert rv["meta"]["databridge_api_version"]

    params = {
        "table": GOOD_TABLES[0],
        "service": service,
        "y": 39.954804,
    }
    response = client.get(f"{public_prefix}/get", params=params)
    rv = response.json()
    assert response.status_code >= 400 and response.status_code < 500
    assert rv["meta"]["databridge_api_version"]


def test_function_bad_params(client: TestClient):
    """Test that an invalid function parameter in the POST request correctly
    generates an error"""
    name = GOOD_TABLES[0]
    data = {"aoseenhu": 2272}
    response = client.post(
        f"{public_prefix}/function", params={"name": name}, json=data
    )
    assert response.status_code >= 400 and response.status_code < 500
    rv = response.json()
    assert "errors" in rv
    assert rv["meta"]["databridge_api_version"]
