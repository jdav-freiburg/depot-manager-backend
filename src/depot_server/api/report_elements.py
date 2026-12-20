from typing import List
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Body, HTTPException, Response

from depot_server.api.models import ReportElement, ReportElementInWrite
from depot_server.db import DbReportElement, collections
from depot_server.auth import Permission, get_current_user, require

router = APIRouter()


@router.get(
    '/report-elements',
    tags=['Report Element'],
    response_model=List[ReportElement],
    dependencies=[Depends(get_current_user)],
)
async def get_report_elements(
) -> List[ReportElement]:
    return [
        ReportElement.model_validate(report_element, from_attributes=True)
        async for report_element in collections.report_element_collection.find({})
    ]


@router.get(
    '/report-elements/{report_element_id}',
    tags=['Report Element'],
    response_model=ReportElement,
    dependencies=[Depends(get_current_user)],
)
async def get_report_element(
        report_element_id: UUID,
) -> ReportElement:
    report_element_data = await collections.report_element_collection.find_one({'_id': report_element_id})
    if report_element_data is None:
        raise HTTPException(404)
    return ReportElement.model_validate(report_element_data, from_attributes=True)


@router.post(
    '/report-elements',
    tags=['Report Element'],
    response_model=ReportElement,
    status_code=201,
    dependencies=[Depends(require(Permission.REPORT_EDIT))],
)
async def create_report_element(
        report_element: ReportElementInWrite = Body(...),
) -> ReportElement:
    db_report_element = DbReportElement(
        id=uuid4(),
        **report_element.model_dump()
    )
    await collections.report_element_collection.insert_one(db_report_element)
    return ReportElement.model_validate(db_report_element, from_attributes=True)


@router.put(
    '/report-elements/{report_element_id}',
    tags=['Report Element'],
    response_model=ReportElement,
    dependencies=[Depends(require(Permission.REPORT_EDIT))],
)
async def update_report_element(
        report_element_id: UUID,
        report_element: ReportElementInWrite = Body(...),
) -> ReportElement:
    db_report_element = DbReportElement(
        id=report_element_id,
        **report_element.model_dump()
    )
    if not await collections.report_element_collection.replace_one(db_report_element):
        raise HTTPException(404, f"No report_element for id {report_element_id}")
    return ReportElement.model_validate(db_report_element, from_attributes=True)


@router.delete(
    '/report-elements/{report_element_id}',
    tags=['Report Element'],
    status_code=204,
    response_class=Response,
    dependencies=[Depends(require(Permission.REPORT_EDIT))],
)
async def delete_report_element(
        report_element_id: UUID,
) -> None:
    if not await collections.report_element_collection.delete_one({'_id': report_element_id}):
        raise HTTPException(404, f"No report_element for id {report_element_id}")
    await collections.report_profile_collection.update_many(
        {'elements': report_element_id}, {'$pull': {'elements': report_element_id}}
    )
    await collections.item_state_collection.update_many(
        {'report.report_element_id': report_element_id}, {'$pull': {'report': {'report_element_id': report_element_id}}}
    )
