"""Tests that run in real Home Assistant with a simulated lamp.

Needs its own environment, see "Tests" in the README. Copy custom_components
and tests/fake_lamp.py next to this file before running it.
"""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER
from homeassistant.loader import async_get_integration
from pytest_homeassistant_custom_component.common import MockConfigEntry
D="arcadia_lumenize"; A="AA:BB:CC:11:22:33"
import custom_components.arcadia_lumenize.light, custom_components.arcadia_lumenize.transport
from fake_lamp import FakeLamp
T="custom_components.arcadia_lumenize"

@pytest.fixture(autouse=True)
def env(hass, enable_custom_integrations):
    hass.config.components.add("bluetooth")
    lamps=[]
    async def est(self,**k):
        l=lamps[-1] if lamps else FakeLamp("5829"); l.is_connected=True; lamps.append(l); return l
    with patch(T+".transport.ArcadiaBleTransport._establish_connection",est), \
         patch(T+".transport.async_scanner_count",return_value=1), \
         patch(T+".light.bluetooth_component.async_scanner_count",return_value=1), \
         patch(T+".transport.SLOT_RELEASE_DELAY",0), \
         patch(T+".transport.COMMAND_SETTLE_DELAY",0), \
         patch(T+".transport.PASSWORD_SETTLE_DELAY",0), \
         patch(T+".transport.SCHEDULE_SETTLE_DELAY",0), \
         patch(T+".device.bluetooth.async_address_present",return_value=True), \
         patch(T+".device.bluetooth.async_last_service_info",return_value=None):
        yield lamps

async def test_version(hass):
    i=await async_get_integration(hass,D)
    assert i.version

async def test_existing_light_then_options(hass, env):
    e=MockConfigEntry(domain=D,data={"address":A,"name":"T5"},options={"connection_mode":"persistent"},unique_id=A)
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done(wait_background_tasks=False)
    import asyncio; await asyncio.sleep(.1)
    lid=hass.states.async_entity_ids("light")[0]
    await hass.services.async_call("light","turn_on",{"entity_id":lid,"brightness_pct":60},blocking=True)
    assert env[-1].level==80 and hass.states.get(lid).attributes["brightness"]==round(.8*255)
    errs=[s for s in hass.states.async_all("sensor") if s.state=="password_rejected"]
    assert errs and "ble_status" in errs[0].entity_id
    for bad in ("123","abcd"):
        f=await hass.config_entries.options.async_init(e.entry_id)
        assert f["type"]=="menu" and f["menu_options"]==["settings","edit_schedule","set_password"]
        f=await hass.config_entries.options.async_configure(f["flow_id"],{"next_step_id":"set_password"})
        r=await hass.config_entries.options.async_configure(f["flow_id"],{"password":bad})
        assert r["type"]=="form" and r["errors"]=={"password":"invalid_password"}
        r=await hass.config_entries.options.async_configure(f["flow_id"],{"password":"5829"})
        assert r["type"]=="create_entry" and e.options["password"]=="5829"
        # The settings form does not show the password, and keeps it.
        f=await hass.config_entries.options.async_init(e.entry_id)
        f=await hass.config_entries.options.async_configure(f["flow_id"],{"next_step_id":"settings"})
        assert "password" not in f["data_schema"].schema
        r=await hass.config_entries.options.async_configure(f["flow_id"],{"lamp_type":"pro_t5","connection_mode":"persistent","status_polling":False,"status_poll_interval":30})
        assert r["type"]=="create_entry" and e.options["password"]=="5829"
    await hass.async_block_till_done(wait_background_tasks=False); await asyncio.sleep(.1)
    await hass.services.async_call("light","turn_on",{"entity_id":lid,"brightness_pct":60},blocking=True)
    assert env[-1].level==60 and hass.states.get(lid).state=="on"
    await hass.services.async_call("light","turn_off",{"entity_id":lid},blocking=True)
    assert env[-1].level==0 and hass.states.get(lid).state=="off"
    from homeassistant.helpers import device_registry as dr
    devs=dr.async_entries_for_config_entry(dr.async_get(hass),e.entry_id)
    assert [d.manufacturer for d in devs]==["Arcadia / LumenIZE"]
    assert [d.model for d in devs]==["LumenIZE Pro T5 UVB"]
    assert [d.configuration_url for d in devs]==[f"homeassistant://config/integrations/integration/{D}"]
    assert await hass.config_entries.async_unload(e.entry_id)

@pytest.mark.parametrize("src",[SOURCE_USER,SOURCE_BLUETOOTH])
async def test_new_light(hass, env, src):
    data=None if src==SOURCE_USER else SimpleNamespace(name="Arcadia1",address=A,connectable=True)
    with patch(T+".async_setup_entry",return_value=True):
        r=await hass.config_entries.flow.async_init(D,context={"source":src},data=data)
        assert r["type"]=="form"
        i={"lamp_type":"pro_t5","password":"12","connection_mode":"temporary","status_polling":True,"status_poll_interval":30,"name":"T5"}
        if src==SOURCE_USER: i["address"]=A
        r=await hass.config_entries.flow.async_configure(r["flow_id"],i)
        assert r["errors"]=={"password":"invalid_password"}
        r=await hass.config_entries.flow.async_configure(r["flow_id"],{**i,"password":"0829"})
        assert r["type"]=="create_entry" and r["options"]["password"]=="0829" and r["title"]=="T5" and r["options"]["lamp_type"]=="pro_t5"

@pytest.mark.parametrize("lang",["en","en-GB"])
async def test_labels(hass, env, lang):
    from homeassistant.helpers.translation import async_get_translations
    c=await async_get_translations(hass,lang,"config",[D])
    o=await async_get_translations(hass,lang,"options",[D])
    P=f"component.{D}."
    assert c[P+"config.step.user.data.lamp_type"]=="Lamp type"
    assert c[P+"config.step.bluetooth_confirm.data.lamp_type"]=="Lamp type"
    assert o[P+"options.step.settings.data.lamp_type"]=="Lamp type"
    r=await hass.config_entries.flow.async_init(D,context={"source":SOURCE_USER})
    sel=next(v for k,v in r["data_schema"].schema.items() if k=="lamp_type")
    assert [x["label"] for x in sel.config["options"]]==["LumenIZE Pro T5 UVB","LumenIZE LED Bar"]

@pytest.mark.parametrize("name,default,other",[("Arcadia1","led_bar","pro_t5"),("Arcadia2","pro_t5","led_bar"),("Arcadia9","led_bar","pro_t5")])
async def test_detect(hass, env, name, default, other):
    def dflt(r): return next(k.default() for k in r["data_schema"].schema if k=="lamp_type")
    with patch(T+".async_setup_entry",return_value=True):
        r=await hass.config_entries.flow.async_init(D,context={"source":SOURCE_BLUETOOTH},data=SimpleNamespace(name=name,address=A,connectable=True))
        assert dflt(r)==default
        i={"lamp_type":other,"password":"12","connection_mode":"persistent","status_polling":False,"status_poll_interval":30}
        r=await hass.config_entries.flow.async_configure(r["flow_id"],i)
        assert r["errors"] and dflt(r)==other
        r=await hass.config_entries.flow.async_configure(r["flow_id"],{**i,"password":"5829"})
        assert r["options"]["lamp_type"]==other

OLD=[{"time":"08:00","percent":50},{"time":"20:00","percent":0}]
NEW=[{"time":"07:30","percent":100},{"time":"21:00","percent":0}]

async def start(hass, **options):
    e=MockConfigEntry(domain=D,data={"address":A,"name":"T5"},options={"connection_mode":"persistent","password":"5829","lamp_type":"pro_t5",**options},unique_id=A)
    e.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry_id)
    await hass.async_block_till_done(wait_background_tasks=False)
    await asyncio.sleep(.1)
    return e

def entity(hass, domain):
    ids=[i for i in hass.states.async_entity_ids(domain) if "t5" in i and not i.endswith("password_lock")]
    assert len(ids)==1
    return ids[0]

async def test_entities_and_ids(hass, env):
    from homeassistant.helpers import entity_registry as er
    e=await start(hass)
    ids={x.unique_id for x in er.async_entries_for_config_entry(er.async_get(hass),e.entry_id)}
    M=A.replace(":","_")
    assert {f"arcadia_lumenize_{M}",f"{M}_ble_status",f"{M}_ble_connected",f"{M}_auto",f"{M}_schedule",f"{M}_password_lock"}<=ids
    assert hass.states.get(entity(hass,"light")).state=="on"
    assert hass.states.get(entity(hass,"switch")).state=="off"
    assert hass.states.get(entity(hass,"switch")).attributes["friendly_name"]=="T5 Auto"
    assert hass.states.get(entity(hass,"select")).attributes["friendly_name"]=="T5 Schedule"
    from homeassistant.util import dt as dt_util
    assert env[-1].clock[5]==dt_util.now().hour
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_auto_and_picker(hass, env):
    e=await start(hass); lamp=env[-1]
    sw,se,li=entity(hass,"switch"),entity(hass,"select"),entity(hass,"light")
    await hass.services.async_call("select","select_option",{"entity_id":se,"option":"Light Cycle 1"},blocking=True)
    assert not lamp.auto and hass.states.get(se).state=="Light Cycle 1"
    await hass.services.async_call("switch","turn_on",{"entity_id":sw},blocking=True)
    assert (lamp.auto,lamp.mode)==(True,0) and hass.states.get(sw).state=="on"
    await hass.services.async_call("light","turn_on",{"entity_id":li,"brightness_pct":60},blocking=True)
    assert (lamp.auto,lamp.level,lamp.mode)==(False,60,2)
    assert hass.states.get(sw).state=="off" and hass.states.get(se).state=="Light Cycle 1"
    from homeassistant.exceptions import HomeAssistantError
    lamp.ignore_status_writes=True
    with pytest.raises(HomeAssistantError,match="did not confirm"):
        await hass.services.async_call("switch","turn_on",{"entity_id":sw},blocking=True)
    assert hass.states.get(sw).state=="off"
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_failed_restore_after_disconnect_shows_unknown(hass, env):
    from custom_components.arcadia_lumenize.errors import ArcadiaError
    from custom_components.arcadia_lumenize.protocol import SchedulePoint
    e=await start(hass,connection_mode="temporary",status_polling=False); lamp=env[-1]
    device=hass.data[D][e.entry_id]; sw,li=entity(hass,"switch"),entity(hass,"light")
    assert hass.states.get(sw).state=="off" and hass.states.get(li).state=="on"
    lamp.drop_link_after_schedule_write=True
    establish=device._transport._establish_connection
    async def fail_after_write(**kwargs):
        if lamp.sent(3,0xF1):
            raise RuntimeError("lamp out of range")
        return await establish(**kwargs)
    with patch.object(device._transport,"_establish_connection",fail_after_write), \
         patch(T+".transport.RESTORE_DELAYS",(0,0)):
        with pytest.raises(ArcadiaError) as error:
            await device.async_set_schedule(5,[SchedulePoint(7,30,100),SchedulePoint(21,0,0)])
    assert error.value.translation_key=="restore_failed"
    assert hass.states.get(sw).state=="unknown" and hass.states.get(li).state=="unknown"
    await device.async_request_status_update()
    assert hass.states.get(sw).state=="on"
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_light_follows_schedule_with_auto_on(hass, env):
    e=await start(hass); lamp=env[-1]; lamp.level=100; lamp.schedules[2]=[(0,0,0)]; lamp.schedules[3]=[(0,0,72)]
    sw,se,li=entity(hass,"switch"),entity(hass,"select"),entity(hass,"light")
    await hass.services.async_call("switch","turn_on",{"entity_id":sw},blocking=True)
    assert lamp.level==100 and hass.states.get(li).state=="off"
    await hass.services.async_call("select","select_option",{"entity_id":se,"option":"Custom Schedule 2"},blocking=True)
    assert hass.states.get(li).state=="on" and hass.states.get(li).attributes["brightness"]==round(.72*255)
    await hass.services.async_call("select","select_option",{"entity_id":se,"option":"Light Cycle 1"},blocking=True)
    assert hass.states.get(li).state=="unknown"
    await hass.services.async_call("switch","turn_off",{"entity_id":sw},blocking=True)
    assert (lamp.auto,lamp.level)==(False,0) and hass.states.get(li).state=="off"
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_restore_after_restart(hass, env):
    from homeassistant.core import State
    from pytest_homeassistant_custom_component.common import mock_restore_cache
    mock_restore_cache(hass,[State("select.t5_schedule","Light Cycle 2"),State("light.t5_t5","off",{"brightness":255}),State("light.t5","off",{"brightness":255})])
    e=await start(hass)
    assert hass.states.get(entity(hass,"select")).state=="Light Cycle 2"
    li=hass.states.get(entity(hass,"light"))
    assert li.state=="on" and li.attributes["brightness"]==round(.8*255)
    assert await hass.config_entries.async_unload(e.entry_id)

@pytest.mark.parametrize("stored,shown",[("Custom Mode 4","Custom Schedule 4"),("unavailable","Custom Schedule 1")])
async def test_restore_old_name(hass, env, stored, shown):
    from homeassistant.core import State
    from pytest_homeassistant_custom_component.common import mock_restore_cache
    mock_restore_cache(hass,[State("select.t5_schedule",stored)])
    e=await start(hass)
    assert hass.states.get(entity(hass,"select")).state==shown
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_schedule_actions(hass, env):
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
    e=await start(hass); lamp=env[-1]; lamp.auto,lamp.mode,lamp.level=True,1,55
    async def do(name,**data):
        return await hass.services.async_call(D,name,{"config_entry_id":e.entry_id,"mode":"Custom Schedule 3",**data},blocking=True,return_response=True)
    assert await do("get_schedule")=={"mode":"Custom Schedule 3","points":OLD}
    assert await do("set_schedule",points=NEW)=={"mode":"Custom Schedule 3","points":NEW,"previous_points":OLD}
    assert lamp.schedules[4]==[(7,30,100),(21,0,0)] and (lamp.auto,lamp.mode,lamp.level)==(True,1,55)
    # The backup in the response can be sent back as it is.
    await do("set_schedule",points=OLD)
    assert lamp.schedules[4]==[(8,0,72),(20,0,0)]
    for bad,text in (({"mode":"Light Cycle 1"},"built in"),({"points":[]},"at least one"),({"points":[{"time":"25:00","percent":1}]},"25:00"),({"config_entry_id":"x"},"not loaded")):
        with pytest.raises(ServiceValidationError,match=text):
            await do("set_schedule",**{"points":NEW,**bad})
    lamp.ignore_schedule_writes=True
    with pytest.raises(HomeAssistantError,match="08:00=50, 20:00=0"):
        await do("set_schedule",points=NEW)
    assert (lamp.auto,lamp.mode,lamp.level)==(True,1,55)
    assert await hass.config_entries.async_unload(e.entry_id)

@pytest.mark.parametrize("group,allowed",[("system-admin",True),("system-users",False),("system-read-only",False)])
async def test_only_admins_write_schedules(hass, env, group, allowed):
    from homeassistant.core import Context
    from homeassistant.exceptions import Unauthorized
    # The first user becomes the owner, who is always an admin.
    await hass.auth.async_create_user("Owner")
    user=await hass.auth.async_create_user("Someone",group_ids=[group])
    e=await start(hass); lamp=env[-1]; before=list(lamp.schedules[4])
    def write(context):
        return hass.services.async_call(D,"set_schedule",{"config_entry_id":e.entry_id,"mode":"Custom Schedule 3","points":NEW},blocking=True,context=context)
    if allowed:
        await write(Context(user_id=user.id))
    else:
        with pytest.raises(Unauthorized):
            await write(Context(user_id=user.id))
        assert lamp.schedules[4]==before
        # Automations run without a user.
        await write(Context())
    assert lamp.schedules[4]==[(7,30,100),(21,0,0)]
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_edit_schedule_form(hass, env):
    e=await start(hass); lamp=env[-1]; options=dict(e.options)
    o=hass.config_entries.options
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
    assert f["step_id"]=="edit_schedule"
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 5"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"schedule_points"})
    shown=lambda r: next(k.description["suggested_value"] for k in r["data_schema"].schema)
    assert f["step_id"]=="schedule_points" and shown(f)==[{"time":"08:00:00","percent":50},{"time":"20:00:00","percent":0}]
    field=next(iter(f["data_schema"].schema.values())).serialize()["selector"]["object"]
    assert field["multiple"] and field["fields"]["percent"]["selector"]["number"]["mode"]=="slider"
    twice=[{"time":"08:00:00","percent":10},{"time":"08:00:00","percent":20}]
    f=await o.async_configure(f["flow_id"],{"points":twice})
    assert f["errors"]=={"base":"schedule_duplicate_time"} and f["description_placeholders"]["value"]=="08:00" and shown(f)==twice
    f=await o.async_configure(f["flow_id"],{})
    assert f["errors"]=={"base":"schedule_empty"}
    before=list(lamp.schedules[6])
    off,on,noon={"time":"21:00:00","percent":0},{"time":"07:30:00","percent":100},{"time":"12:00:00","percent":51}
    f=await o.async_configure(f["flow_id"],{"points":[off,on]})
    assert f["step_id"]=="review_schedule" and f["menu_options"]==["write_schedule","change_points","cancel_schedule"]
    assert f["description_placeholders"]=={"mode":"Custom Schedule 5","points":table("08:00 50%","20:00 0%"),"new_points":table("07:30 100%","21:00 0%")}
    f=await o.async_configure(f["flow_id"],{"next_step_id":"change_points"})
    assert f["step_id"]=="schedule_points" and shown(f)==[on,off]
    # 52% has the same level as 51%, but is shown as entered.
    f=await o.async_configure(f["flow_id"],{"points":[on,off,{**noon,"percent":52.0}]})
    assert f["description_placeholders"]["new_points"]==table("07:30 100%","12:00 52%","21:00 0%")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"cancel_schedule"})
    assert f["step_id"]=="edit_schedule" and not f["errors"]
    assert lamp.schedules[6]==before and lamp.sent(3,0xF1)==[]
    # After cancelling, Edit starts from the lamp's own steps again.
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 5"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"schedule_points"})
    assert shown(f)==[{"time":"08:00:00","percent":50},{"time":"20:00:00","percent":0}]
    f=await o.async_configure(f["flow_id"],{"points":[on,noon,off]})
    # A failed write keeps the points, so it can be tried again.
    lamp.ignore_schedule_writes=True
    f=await o.async_configure(f["flow_id"],{"next_step_id":"write_schedule"})
    assert f["step_id"]=="schedule_points" and f["errors"]=={"base":"schedule_mismatch"} and shown(f)==[on,noon,off]
    lamp.ignore_schedule_writes=False
    f=await o.async_configure(f["flow_id"],{"points":[on,noon,off]})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"write_schedule"})
    assert f["type"]=="create_entry" and lamp.schedules[6]==[(7,30,100),(12,0,73),(21,0,0)]
    # Saving a schedule does not change the options or reload the lamp.
    assert dict(e.options)==options and len(env)==1
    assert await hass.config_entries.async_unload(e.entry_id)

def table(*steps):
    """The expected HTML for up to three steps."""
    cells="".join("<td>{} <b>{}</b></td>".format(*s.split(" ",1)) for s in steps)+"<td></td>"*(3-len(steps))
    return f'<table role="presentation" width="100%"><tr>{cells}</tr></table>'

def test_steps_table():
    from custom_components.arcadia_lumenize.config_flow import _steps_table
    for count,rows in ((1,1),(3,1),(4,2),(16,6),(48,16)):
        html=_steps_table([(f"{i//2:02d}:{i%2*30:02d}","5%") for i in range(count)])
        # A blank line would end the HTML block in Markdown.
        assert html.count("<tr>")==rows and html.count("<td>")==rows*3 and "\n" not in html
        assert html.count("<b>")==count

def labels(form):
    field=next(iter(form["data_schema"].schema.values()))
    return [x["label"] for x in field.config["options"]]

@pytest.mark.parametrize("lang,empty,point,points",[("en","empty","step","steps"),("de","leer","Schritt","Schritte")])
async def test_schedule_list(hass, env, lang, empty, point, points):
    hass.config.language=lang
    e=await start(hass); lamp=env[-1]; lamp.schedules[3]=[]; lamp.schedules[4]=[(9,0,72)]
    o=hass.config_entries.options
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
    assert labels(f)==[f"Custom Schedule 1 (2 {points})",f"Custom Schedule 2 ({empty})",f"Custom Schedule 3 (1 {point})",f"Custom Schedule 4 (2 {points})",f"Custom Schedule 5 (2 {points})"]
    assert f["description_placeholders"]["copied"]=="-"
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 2"})
    assert f["type"]=="menu" and f["menu_options"]==["schedule_points","cancel_schedule"]
    assert lamp.sent(3,0xF1)==[]
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_copy_paste_and_clear(hass, env):
    e=await start(hass); lamp=env[-1]; options=dict(e.options); o=hass.config_entries.options
    # A level without a percentage must survive the copy.
    lamp.schedules[4]=[(9,0,20),(10,0,72)]; lamp.schedules[3]=[]
    async def pick(name):
        f=await o.async_init(e.entry_id)
        f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
        return await o.async_configure(f["flow_id"],{"mode":name})
    f=await pick("Custom Schedule 3")
    assert f["menu_options"]==["schedule_points","copy_schedule","clear_schedule","cancel_schedule"]
    f=await o.async_configure(f["flow_id"],{"next_step_id":"copy_schedule"})
    assert f["step_id"]=="edit_schedule" and f["description_placeholders"]["copied"]=="Custom Schedule 3"
    o.async_abort(f["flow_id"])
    # The copy outlives the window, and the lamp's own schedule.
    lamp.schedules[4]=[(1,0,0)]
    f=await pick("Custom Schedule 2")
    assert f["menu_options"]==["schedule_points","paste_schedule","cancel_schedule"]
    f=await o.async_configure(f["flow_id"],{"next_step_id":"paste_schedule"})
    assert f["step_id"]=="paste_schedule" and lamp.sent(3,0xF1)==[]
    assert f["description_placeholders"]=={"mode":"Custom Schedule 2","points":"empty","copied":"Custom Schedule 3","new_points":table("09:00 level 20","10:00 50%")}
    async def paste_again(f):
        f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 2"})
        return await o.async_configure(f["flow_id"],{"next_step_id":"paste_schedule"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"cancel_schedule"})
    assert f["step_id"]=="edit_schedule" and not f["errors"] and lamp.sent(3,0xF1)==[]
    f=await paste_again(f)
    lamp.ignore_schedule_writes=True
    f=await o.async_configure(f["flow_id"],{"next_step_id":"write_copy"})
    # What the lamp holds after a failed write is not known for certain.
    assert f["step_id"]=="edit_schedule" and f["errors"]=={"base":"schedule_mismatch"} and labels(f)[1]=="Custom Schedule 2"
    lamp.ignore_schedule_writes=False
    f=await paste_again(f)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"write_copy"})
    assert f["step_id"]=="edit_schedule" and not f["errors"] and lamp.schedules[3]==[(9,0,20),(10,0,72)]
    assert labels(f)[1]=="Custom Schedule 2 (2 steps)"
    # This level cannot be edited as a percentage.
    f=await pick("Custom Schedule 2")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"schedule_points"})
    assert f["step_id"]=="edit_schedule" and f["errors"]=={"base":"schedule_unknown_level"}
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 2"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"clear_schedule"})
    assert f["step_id"]=="clear_schedule" and f["menu_options"]==["clear_confirmed","cancel_schedule"] and lamp.schedules[3]
    f=await o.async_configure(f["flow_id"],{"next_step_id":"clear_confirmed"})
    assert f["step_id"]=="edit_schedule" and not f["errors"] and lamp.schedules[3]==[]
    assert labels(f)[1]=="Custom Schedule 2 (empty)"
    # The same window goes on working after that.
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 2"})
    assert f["menu_options"]==["schedule_points","paste_schedule","cancel_schedule"] and f["description_placeholders"]["points"]=="empty"
    # Custom Schedule 1 is the one shown in the picker.
    f=await pick("Custom Schedule 1")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"clear_schedule"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"clear_confirmed"})
    assert f["step_id"]=="edit_schedule" and f["errors"]=={"base":"schedule_in_use"} and lamp.schedules[2]
    assert labels(f)[0]=="Custom Schedule 1 (2 steps)"
    assert dict(e.options)==options and len(env)==1
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_paste_keeps_the_reviewed_copy_when_another_window_copies(hass, env):
    e=await start(hass); lamp=env[-1]; o=hass.config_entries.options
    lamp.schedules[4]=[(9,0,72)]; lamp.schedules[5]=[(10,0,90)]; lamp.schedules[3]=[]
    first=await o.async_init(e.entry_id)
    first=await o.async_configure(first["flow_id"],{"next_step_id":"edit_schedule"})
    first=await o.async_configure(first["flow_id"],{"mode":"Custom Schedule 3"})
    first=await o.async_configure(first["flow_id"],{"next_step_id":"copy_schedule"})
    second=await o.async_init(e.entry_id)
    second=await o.async_configure(second["flow_id"],{"next_step_id":"edit_schedule"})
    second=await o.async_configure(second["flow_id"],{"mode":"Custom Schedule 2"})
    second=await o.async_configure(second["flow_id"],{"next_step_id":"paste_schedule"})
    assert second["description_placeholders"]["new_points"]==table("09:00 50%")
    first=await o.async_configure(first["flow_id"],{"mode":"Custom Schedule 4"})
    first=await o.async_configure(first["flow_id"],{"next_step_id":"copy_schedule"})
    assert first["description_placeholders"]["copied"]=="Custom Schedule 4"
    second=await o.async_configure(second["flow_id"],{"next_step_id":"write_copy"})
    assert not second["errors"] and lamp.schedules[3]==[(9,0,72)]
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_one_unreadable_schedule(hass, env):
    e=await start(hass); lamp=env[-1]; o=hass.config_entries.options; del lamp.schedules[4]
    f=await o.async_init(e.entry_id)
    with patch(T+".transport.SCHEDULE_REPLY_TIMEOUT",.01):
        f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
    assert not f["errors"] and labels(f)[2]=="Custom Schedule 3" and labels(f)[4]=="Custom Schedule 5 (2 steps)"
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_led_bar_schedule_form_uses_direct_percentages(hass, env):
    e=await start(hass,lamp_type="led_bar"); lamp=env[-1]
    lamp.schedules[6]=[(0,0,8),(12,0,49)]
    o=hass.config_entries.options
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 5"})
    assert f["description_placeholders"]["points"]==table("00:00 8%","12:00 49%")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"schedule_points"})
    shown=next(k.description["suggested_value"] for k in f["data_schema"].schema)
    assert shown==[{"time":"00:00:00","percent":8},{"time":"12:00:00","percent":49}]
    points=[{"time":"00:00:00","percent":8},{"time":"12:00:00","percent":50}]
    f=await o.async_configure(f["flow_id"],{"points":points})
    assert f["step_id"]=="review_schedule" and f["description_placeholders"]["new_points"]==table("00:00 8%","12:00 50%")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"write_schedule"})
    assert f["type"]=="create_entry" and lamp.schedules[6]==[(0,0,8),(12,0,50)]
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_led_bar_copy_paste_and_clear(hass, env):
    e=await start(hass,lamp_type="led_bar"); lamp=env[-1]; o=hass.config_entries.options
    lamp.schedules[4]=[(0,0,8),(12,0,49)]
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 3"})
    assert f["description_placeholders"]["points"]==table("00:00 8%","12:00 49%")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"copy_schedule"})
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 2"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"paste_schedule"})
    assert f["description_placeholders"]["new_points"]==table("00:00 8%","12:00 49%")
    f=await o.async_configure(f["flow_id"],{"next_step_id":"write_copy"})
    assert not f["errors"] and lamp.schedules[3]==[(0,0,8),(12,0,49)]
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 2"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"clear_schedule"})
    f=await o.async_configure(f["flow_id"],{"next_step_id":"clear_confirmed"})
    assert not f["errors"] and lamp.schedules[3]==[]
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_form_shows_rejected_password(hass, env):
    e=await start(hass,password="1111")
    o=hass.config_entries.options
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"edit_schedule"})
    assert f["step_id"]=="edit_schedule" and f["errors"]=={"base":"password_rejected"}
    f=await o.async_configure(f["flow_id"],{"mode":"Custom Schedule 1"})
    assert f["step_id"]=="edit_schedule" and f["errors"]=={"base":"password_rejected"}
    assert await hass.config_entries.async_unload(e.entry_id)

@pytest.mark.parametrize("lang,auto,schedule",[("en","Auto","Schedule"),("de","Auto","Zeitplan")])
async def test_new_labels(hass, env, lang, auto, schedule):
    from homeassistant.helpers.translation import async_get_translations
    P=f"component.{D}."
    n=await async_get_translations(hass,lang,"entity",[D])
    assert (n[P+"entity.switch.auto.name"],n[P+"entity.select.schedule.name"])==(auto,schedule)
    for category,key in (("services","services.set_schedule.fields.points.name"),("exceptions","exceptions.schedule_empty.message"),("options","options.step.init.menu_options.edit_schedule"),("options","options.step.review_schedule.menu_options.write_schedule"),("options","options.step.schedule_action.menu_options.clear_schedule"),("selector","selector.schedule_points.fields.percent.name")):
        assert P+key in await async_get_translations(hass,lang,category,[D])

async def test_password_lock(hass, env):
    e=await start(hass); lamp=env[-1]; sw="switch.t5_password_lock"
    assert hass.states.get(sw).state=="on"
    for service,protected,shown in (("turn_off",False,"off"),("turn_on",True,"on")):
        await hass.services.async_call("switch",service,{"entity_id":sw},blocking=True)
        assert lamp.protected is protected and hass.states.get(sw).state==shown
    assert lamp.password==bytes([5,8,2,9])
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_set_password_form(hass, env):
    e=await start(hass); lamp=env[-1]; before=dict(e.options); o=hass.config_entries.options
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"set_password"})
    assert next(k.default() for k in f["data_schema"].schema if k=="password")=="5829"
    # A correction and a new password at once would use the wrong login.
    f=await o.async_configure(f["flow_id"],{"password":"1111","new_password":"0417","repeat_password":"0417"})
    assert f["errors"]=={"password":"password_save_first"} and lamp.sent(5,0x0F)==[]
    for new,repeat,errors in (("","0417",{"new_password":"invalid_password"}),("12","12",{"new_password":"invalid_password"}),("0417","0418",{"repeat_password":"password_mismatch"})):
        f=await o.async_configure(f["flow_id"],{"password":"5829","new_password":new,"repeat_password":repeat})
        assert f["errors"]==errors and lamp.sent(5,0x0F)==[]
    lamp.ignore_lock_writes=True
    f=await o.async_configure(f["flow_id"],{"password":"5829","new_password":"0417","repeat_password":"0417"})
    assert f["errors"]=={"base":"password_not_changed"} and dict(e.options)==before
    lamp.ignore_lock_writes=False
    f=await o.async_configure(f["flow_id"],{"password":"5829","new_password":"0417","repeat_password":"0417"})
    assert f["type"]=="create_entry" and dict(e.options)=={**before,"password":"0417"}
    await hass.async_block_till_done(wait_background_tasks=False); await asyncio.sleep(.1)
    assert lamp.password==bytes([0,4,1,7]) and lamp.logged_in
    assert not [s for s in hass.states.async_all("sensor") if s.state=="password_rejected"]
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_new_password_turns_the_lock_on(hass, env):
    e=await start(hass); lamp=env[-1]; o=hass.config_entries.options; sw="switch.t5_password_lock"
    await hass.services.async_call("switch","turn_off",{"entity_id":sw},blocking=True)
    assert not lamp.protected
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"set_password"})
    f=await o.async_configure(f["flow_id"],{"password":"5829","new_password":"0417","repeat_password":"0417"})
    assert f["type"]=="create_entry" and e.options["password"]=="0417"
    assert lamp.protected and lamp.password==bytes([0,4,1,7])
    await hass.async_block_till_done(wait_background_tasks=False); await asyncio.sleep(.1)
    assert hass.states.get(sw).state=="on"
    assert await hass.config_entries.async_unload(e.entry_id)

@pytest.mark.parametrize("mode",["persistent","temporary"])
async def test_new_password_does_not_reload(hass, env, mode):
    e=await start(hass,connection_mode=mode); lamp=env[-1]; o=hass.config_entries.options
    device=hass.data[D][e.entry_id]; seen=[]
    hass.bus.async_listen("state_changed",lambda ev: seen.append(ev.data["new_state"].state))
    async def password(**data):
        f=await o.async_init(e.entry_id)
        f=await o.async_configure(f["flow_id"],{"next_step_id":"set_password"})
        f=await o.async_configure(f["flow_id"],data)
        assert f["type"]=="create_entry"
        await hass.async_block_till_done(wait_background_tasks=False); await asyncio.sleep(.1)
    await password(password="5829",new_password="0417",repeat_password="0417")
    assert e.options["password"]=="0417" and lamp.password==bytes([0,4,1,7])
    assert hass.data[D][e.entry_id] is device and "unavailable" not in seen
    # The running connection logs in with the new password.
    lamp.is_connected=False
    assert await device.async_turn_on(40) and lamp.level==40 and lamp.logged_in
    # It also works from a fresh start, and a correction still reloads.
    assert await hass.config_entries.async_reload(e.entry_id)
    assert lamp.logged_in
    device=hass.data[D][e.entry_id]
    await password(password="1111")
    assert hass.data[D][e.entry_id] is not device and not lamp.logged_in
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_settings_that_do_not_reload(hass, env):
    from homeassistant.helpers import device_registry as dr
    e=await start(hass,connection_mode="temporary",status_polling=True,status_poll_interval=30,lamp_type="led_bar")
    lamp=env[-1]; o=hass.config_entries.options; device=hass.data[D][e.entry_id]; seen=[]
    hass.bus.async_listen("state_changed",lambda ev: seen.append(ev.data["new_state"].state))
    model=lambda: dr.async_entries_for_config_entry(dr.async_get(hass),e.entry_id)[0].model
    async def settings(**data):
        f=await o.async_init(e.entry_id)
        f=await o.async_configure(f["flow_id"],{"next_step_id":"settings"})
        f=await o.async_configure(f["flow_id"],{"lamp_type":"pro_t5","connection_mode":"temporary","status_polling":True,"status_poll_interval":30,**data})
        assert f["type"]=="create_entry"
        await hass.async_block_till_done(wait_background_tasks=False); await asyncio.sleep(.1)
    before=model()
    get=lambda: hass.services.async_call(D,"get_schedule",{"config_entry_id":e.entry_id,"mode":"Custom Schedule 2"},blocking=True,return_response=True)
    assert (await get())["points"][0]["percent"]==72
    await settings()
    assert model()==device.model!=before and (await get())["points"][0]["percent"]==50
    first=device._status_poll_coordinator
    await settings(status_poll_interval=45)
    poll=device._status_poll_coordinator
    assert poll is not first and poll.update_interval.total_seconds()==45 and first._unsub_refresh is None
    # The new interval really polls the lamp.
    polls=len(lamp.sent(2,0x0F)); await poll.async_refresh(); assert len(lamp.sent(2,0x0F))>polls
    await settings(status_polling=False)
    assert device._status_poll_coordinator is None and poll._unsub_refresh is None
    await settings()
    assert device._status_poll_coordinator.last_update_success
    assert hass.data[D][e.entry_id] is device and "unavailable" not in seen
    await settings(connection_mode="persistent")
    assert hass.data[D][e.entry_id] is not device
    assert await hass.config_entries.async_unload(e.entry_id)

async def test_window_closed_during_password_change(hass, env):
    from homeassistant.data_entry_flow import UnknownFlow
    e=await start(hass); lamp=env[-1]; before=dict(e.options); o=hass.config_entries.options
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"set_password"})
    with patch(T+".transport.PASSWORD_SETTLE_DELAY",.2):
        change=asyncio.create_task(o.async_configure(f["flow_id"],{"password":"5829","new_password":"0417","repeat_password":"0417"}))
        await asyncio.sleep(.1)
        assert lamp.sent(5,0x0F)
        o.async_abort(f["flow_id"])
        with pytest.raises(UnknownFlow):
            await change
    # The lamp has the new password, so Home Assistant must have saved it.
    assert lamp.password==bytes([0,4,1,7]) and dict(e.options)=={**before,"password":"0417"}
    await hass.async_block_till_done(wait_background_tasks=False); await asyncio.sleep(.1)
    assert lamp.logged_in
    assert await hass.config_entries.async_unload(e.entry_id)

@pytest.mark.parametrize("phase",["write","relogin"])
@pytest.mark.parametrize("accepted",[True,False])
async def test_cancelled_password_change_finishes(hass, env, phase, accepted):
    e=await start(hass); lamp=env[-1]; before=dict(e.options); o=hass.config_entries.options
    device=hass.data[D][e.entry_id]; transport=device._transport
    lamp.ignore_lock_writes=not accepted
    entered=asyncio.Event(); resume=asyncio.Event()
    send=transport._send; relogin=transport._login_again
    async def gated_send(client, packet):
        result=await send(client,packet)
        if phase=="write" and packet[:2]==bytes([5,0x0F]):
            entered.set()
            await resume.wait()
        return result
    async def gated_relogin():
        if phase=="relogin":
            entered.set()
            await resume.wait()
        return await relogin()
    f=await o.async_init(e.entry_id)
    f=await o.async_configure(f["flow_id"],{"next_step_id":"set_password"})
    with patch.object(transport,"_send",gated_send), patch.object(transport,"_login_again",gated_relogin):
        change=asyncio.create_task(o.async_configure(f["flow_id"],{"password":"5829","new_password":"0417","repeat_password":"0417"}))
        try:
            await asyncio.wait_for(entered.wait(),2)
            assert lamp.sent(5,0x0F)
            change.cancel()
            with pytest.raises(asyncio.CancelledError):
                await change
        finally:
            resume.set()
        await hass.async_block_till_done(wait_background_tasks=False)
    expected="0417" if accepted else "5829"
    assert lamp.password == bytes(map(int, expected))
    assert device.password == expected
    assert dict(e.options)==({**before,"password":expected} if accepted else before)
    assert await hass.config_entries.async_unload(e.entry_id)

def test_nested_selectors_are_plain():
    # Home Assistant 2025.7 refuses selector objects here.
    from custom_components.arcadia_lumenize.config_flow import SCHEDULE_POINTS_SELECTOR
    fields=SCHEDULE_POINTS_SELECTOR.config["fields"]
    assert set(fields)=={"time","percent"} and all(type(f["selector"]) is dict for f in fields.values())

def test_action_description():
    from pathlib import Path
    from homeassistant.helpers.selector import validate_selector
    from homeassistant.util.yaml import load_yaml_dict
    d=load_yaml_dict(str(Path(custom_components.arcadia_lumenize.__file__).with_name("services.yaml")))
    assert set(d["get_schedule"]["fields"])=={"config_entry_id","mode"}
    assert set(d["set_schedule"]["fields"])=={"config_entry_id","mode","points"}
    for action in d.values():
        for field in action["fields"].values():
            validate_selector(field["selector"])
