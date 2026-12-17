"""[기본] 귀가 경로 진단 — reference.json 의 심야버스 시각표(OA-15334 실값 반영)로 계산.

교체 대상: 서울시 버스 첫·막차(OA-15334)·실시간 도착(OA-1091) + 카카오 길찾기(차량 소요).
시각 범위는 코드에 없고 reference.json(또는 운영자 설정)에 있습니다.
  - 버스: bus_timetables 의 첫차·막차·배차간격(또는 시각 목록)으로 그 시각에 다니는 노선을 찾고
  - 셔틀: service.service_hours(신청 가능 퇴근 시각, 기본 00:00~04:30) 안이면 후보 회차로 계산하고,
    밖이면 '대상 시간이 아님'으로 표시합니다.
"""
from .. import timeutil as T
from ..contracts import Diagnosis, Leg, RouteOption, TripQuery
from ..reference import destination, pickup, workplace
from ..schedule import board_walk_min, ride_min, subway_status, first_bus_info, in_service_hours, next_bus, next_bus_any, route_label, shuttle_runs

__all__ = ["TimetableDiagnoser", "next_bus", "rider_fare"]


def rider_fare(cost: int, riders: int, policy: dict) -> int:
    if riders <= 0:
        return 0
    share = cost / riders * (1 - policy["subsidy_ratio"])
    fare = int(-(-share // 100) * 100)  # 100원 단위 올림
    return max(500, min(policy["fare_cap"], fare))


class TimetableDiagnoser:
    @property
    def is_stub(self):
        """심야버스 시각표가 모두 서울시 실측(OA-15334)이면 실데이터 엔진으로 표시."""
        from ..reference import load_reference
        night = [t for t in load_reference().get("bus_timetables", {}).values() if isinstance(t, dict) and t.get("kind") == "night"]
        return not (night and all(t.get("source") == "OA-15334" for t in night))

    def diagnose(self, query: TripQuery, reference: dict) -> Diagnosis:
        ref = reference
        wp = workplace(ref, query.workplace_id)
        dest = destination(ref, query.destination_id)
        pk = pickup(ref, wp["pickup_id"])
        hub = ref["hub"]
        hub_short = hub["name"].replace(" 정류장", "")
        policy = ref["policy"]
        options = []

        # 1) 버스만: 근무지 → (도보) → 환승 정류장 → 그 시각에 다니는 노선 중 가장 빠른 것
        at_hub = T.add(query.ready_time, wp["walk_to_hub_min"])
        xfer = board_walk_min(ref, dest)  # 환승 정류장 → 실제 타는 정류소 도보
        board_name = dest.get("board_stop_name") or "버스 타는 정류소"
        route, bus = next_bus_any(ref, dest, at_hub)
        if bus:
            gap = T.diff(bus, at_hub) - xfer
            ride = ride_min(dest, route, bus)
            arrive = T.add(bus, ride)
            label = route_label(ref, route)
            options.append(RouteOption(
                id="bus_only", title=f"{label}만 이용", depart=query.ready_time, arrive=arrive,
                outdoor_wait_min=gap, fare=int(ref["bus_timetables"][route].get("fare", 0)),
                legs=[
                    Leg("walk", f"도보 {wp['walk_to_hub_min']}분", f"{wp['name']} → {hub['name']}",
                        query.ready_time, at_hub, wp["walk_to_hub_min"], path=[wp["coord"], hub["coord"]]),
                    *([Leg("walk", f"도보 {xfer}분", f"{hub['name']} → {board_name}", at_hub, T.add(at_hub, xfer), xfer,
                           path=[hub["coord"], dest["board_coord"]])] if xfer else []),
                    Leg("wait", f"대기 {gap}분", f"{board_name if xfer else hub['name']}에서 {label} 기다림",
                        T.add(at_hub, xfer), bus, gap),
                    Leg("bus", label, f"{board_name if xfer else hub['name']} → {dest['stop_name']}", bus, arrive,
                        ride, route=route, path=dest["bus_path"]),
                ]))
        else:
            gap = 999
            fr, ft = first_bus_info(ref, dest)
            options.append(RouteOption(id="bus_only", title="버스만 이용", legs=[], depart=query.ready_time,
                                       arrive="--:--", outdoor_wait_min=gap, fare=0, available=False,
                                       note=f"막차가 끊겼어요. 첫차는 {ft} {route_label(ref, fr)}" if ft else "다니는 버스가 없어요"))

        # 2) 합승 셔틀 + 버스 (환승형)
        at_pickup = T.add(query.ready_time, wp["walk_to_pickup_min"])
        sh_hours = ref["service"].get("service_hours")
        eligible = in_service_hours(ref, query.ready_time)
        run = None if not eligible else next((r for r in shuttle_runs(ref)
                    if 0 <= T.diff(T.add(r, pk["loop_offset_min"]), at_pickup) <= query.max_wait_min), None)
        est_fare = policy.get("transfer_fare", 1000)   # 환승 셔틀 고정 요금(기획안 7-1)
        deadline = None
        shuttle_note = f"{query.max_wait_min}분 안에 지나는 셔틀 회차가 없어요"
        if not eligible:
            shuttle_note = f"합승 셔틀은 {sh_hours[0]}~{sh_hours[1]} 퇴근자를 위한 서비스예요"
        if run:
            board = T.add(run, pk["loop_offset_min"])
            hub_arr = T.add(run, hub["loop_offset_min"])
            deadline = T.add(run, -ref["service"]["apply_deadline_before_run_min"])
            route2, bus2 = next_bus_any(ref, dest, hub_arr)
            if bus2:
                w = T.diff(bus2, hub_arr) - xfer
                ride2 = ride_min(dest, route2, bus2)
                arrive2 = T.add(bus2, ride2)
                label2 = route_label(ref, route2)
                options.append(RouteOption(
                    id="shuttle_transfer", title=f"합승 셔틀 + {label2}", depart=query.ready_time, arrive=arrive2,
                    outdoor_wait_min=w, fare=est_fare,
                    legs=[
                        Leg("walk", f"도보 {wp['walk_to_pickup_min']}분", f"{wp['name']} → {pk['name']}",
                            query.ready_time, at_pickup, wp["walk_to_pickup_min"], path=[wp["coord"], pk["coord"]]),
                        Leg("shuttle", f"합승 셔틀 {board}", f"{pk['name'].split(' (')[0]} → {hub['name']}", board, hub_arr,
                            T.diff(hub_arr, board), path=[pk["coord"], hub["coord"]]),
                        *([Leg("walk", f"도보 {xfer}분", f"{hub['name']} → {board_name}", hub_arr, T.add(hub_arr, xfer), xfer,
                               path=[hub["coord"], dest["board_coord"]])] if xfer else []),
                        Leg("bus", label2, f"{board_name if xfer else hub_short} → {dest['stop_name']} · 환승 대기 약 {w}분",
                            bus2, arrive2, ride2, route=route2, path=dest["bus_path"]),
                    ]))
            else:
                options.append(RouteOption(id="shuttle_transfer", title="합승 셔틀 + 버스", legs=[], depart=query.ready_time,
                                           arrive="--:--", outdoor_wait_min=0, fare=0, available=False,
                                           note="셔틀에서 내린 뒤 갈아탈 버스가 끊긴 시간이에요. 직행형을 확인하세요"))
            # 3) 직행형 (운영자가 직행형을 확정할 때만 실제 배정)
            drive_arr = T.add(hub_arr, dest["direct_drive_min"])
            options.append(RouteOption(
                id="shuttle_direct", title="합승 셔틀 직행", depart=query.ready_time, arrive=drive_arr,
                outdoor_wait_min=0, fare=rider_fare(dest["direct_trip_cost"], 12, policy),
                note="운영자가 직행형으로 편성할 때만 운행돼요",
                legs=[
                    Leg("walk", f"도보 {wp['walk_to_pickup_min']}분", f"{wp['name']} → {pk['name']}",
                        query.ready_time, at_pickup, wp["walk_to_pickup_min"], path=[wp["coord"], pk["coord"]]),
                    Leg("drive", f"합승 셔틀 직행 {board}", f"{pk['name'].split(' (')[0]} → {dest['stop_name']}", board, drive_arr,
                        T.diff(drive_arr, board), path=[pk["coord"], hub["coord"], dest["coord"]]),
                ]))
        else:
            options.append(RouteOption(id="shuttle_transfer", title="합승 셔틀 + 버스", legs=[], depart=query.ready_time,
                                       arrive="--:--", outdoor_wait_min=0, fare=0, available=False, note=shuttle_note))

        shuttle = next((o for o in options if o.id == "shuttle_transfer" and o.available), None)
        direct = next((o for o in options if o.id == "shuttle_direct"), None)
        if shuttle and gap >= 10:
            rec = "shuttle_transfer"
            headline = f"갈아탈 버스까지 {gap}분 공백" if gap < 999 else "버스가 끊긴 시간이에요"
            message = (f"버스만 이용하면 {board_name if xfer else hub_short}에서 {gap}분을 기다려야 해요. " if gap < 999 else "지금은 다니는 버스가 없어요. ") + \
                      f"합승 셔틀은 대기 {shuttle.outdoor_wait_min}분이에요."
        elif shuttle:
            rec = "bus_only"
            headline = f"버스 대기 {gap}분"
            message = "지금은 버스로도 크게 기다리지 않아요. 원하시면 합승 셔틀도 신청할 수 있어요."
        elif direct and gap >= 10:
            rec = "shuttle_direct"
            headline = f"버스까지 {gap}분 공백" if gap < 999 else "버스가 끊긴 시간이에요"
            message = "환승할 버스가 없어 직행 합승 셔틀이 필요한 시간이에요."
        else:
            rec = "bus_only"
            headline = f"버스 대기 {gap}분" if gap < 999 else "이용 가능한 교통편이 적어요"
            message = shuttle_note if not run else "버스로 귀가할 수 있어요."

        if not eligible:
            message = shuttle_note + ". 버스 경로만 안내해 드려요."
        subway = subway_status(ref, wp["coord"], query.ready_time)
        night = [t for t in ref.get("bus_timetables", {}).values() if isinstance(t, dict) and t.get("kind") == "night"]
        real = bool(night) and all(t.get("source") == "OA-15334" for t in night)
        sources = [("버스 시각: 서울시 정류소별 첫차·막차·배차간격(OA-15334)" if real
                    else "버스 시각: 노선 시각표"),
                   "도보 시간: 정류소 좌표(OA-15067) 기반 추정", "셔틀 회차: 운행 가능 시간 안의 후보 회차"]
        return Diagnosis(subway=subway, query=query, gap_min=gap, headline=headline, message=message, options=options,
                         recommended_option_id=rec, apply_deadline=deadline,
                         sources=sources, is_example=not real)
