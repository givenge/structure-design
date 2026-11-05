"""External source versions cannot become current targets through matching numeric revisions."""
import copy
import json
import shutil
import subprocess

import cadquery as cq
import pytest
from fastapi.testclient import TestClient

from app import cad, drawing, topology
from app.main import create_app
from auth_helpers import login
from test_topology_references import change, saved_shape


def external_status(origin):
    return f"仅来源索引：外部来源项目 {origin['project_id']} / 修订 v{origin['design_version']}"


def annotated_box(tmp_path, kind):
    shape = topology.box(10, 8, 5, ['block', 'created'])
    part = cad._part(shape, 'block', '本地方块', 'manufactured', ['block'], 3)
    reference = next(ref for ref in part['topology_refs'] if ref['kind'] == kind and ref['source_status'] == 'unique')
    annotation = {'annotation_id': 'position', 'brep_part_id': 'block',
                  'brep_reference_id': reference['reference_id'], 'brep_design_version': 3,
                  'brep_source_key': reference['source_keys'][0], 'kind': 'linear', 'value': .1,
                  'source_kind': 'user_instruction', 'source_reference': '来源位置要求'}
    project = {'id': 'current-project', 'current_version': 3,
               'geometry': {'design_version': 3, 'parts': [part]}, 'drawing_annotations': [annotation]}
    path = tmp_path / 'block.step'
    cq.exporters.export(shape, str(path))
    return project, cq.importers.importStep(str(path)).val()


@pytest.mark.parametrize('kind', ['face', 'edge', 'vertex'])
def test_foreign_origin_blocks_real_same_version_step_collision_and_current_coordinates(tmp_path, kind):
    project, step = annotated_box(tmp_path, kind)
    origin = {'project_id': 'original-external-project', 'design_version': 3}
    project['drawing_annotations'][0]['topology_origin'] = origin
    original = copy.deepcopy(project)
    pages, statuses = drawing._step_brep_annotation_pages(project, step)
    assert pages == [] and statuses == {'position': external_status(origin)}
    row = drawing._drawing_annotation_rows(project, statuses)[0]
    assert origin['project_id'] in row[0] and '修订 v3' in row[0]
    assert row[-1] == external_status(origin) and '定位 · X ' not in row[0]
    assert project == original


def test_foreign_origin_rows_override_success_status_and_show_original_context_without_projection(tmp_path):
    project, _ = annotated_box(tmp_path, 'face')
    origin = {'project_id': 'first-origin-project', 'design_version': 17}
    project['drawing_annotations'][0].update(topology_origin=origin, brep_design_version=8)
    for statuses in (None, {'position': '同版 STEP 唯一映射，已生成位置引线'}):
        row = drawing._drawing_annotation_rows(project, statuses)[0]
        assert origin['project_id'] in row[0] and '修订 v17' in row[0]
        assert row[-1] == external_status(origin) and '定位 · X ' not in row[0]


@pytest.mark.parametrize('kind', ['face', 'edge', 'vertex'])
def test_no_origin_real_step_mapping_and_rows_keep_existing_behavior(tmp_path, kind):
    project, step = annotated_box(tmp_path, kind)
    project['drawing_annotations'][0]['topology_origin'] = None
    pages, statuses = drawing._step_brep_annotation_pages(project, step)
    assert len(pages) == 1 and statuses == {'position': '同版 STEP 唯一映射，已生成位置引线'}
    row = drawing._drawing_annotation_rows(project, statuses)[0]
    assert '定位 · X ' in row[0] and row[-1] == statuses['position']


def pdf_text(client, project, path):
    response = client.get(f"/api/v1/projects/{project['id']}/export/pdf?version={project['current_version']}")
    assert response.status_code == 200 and response.content.startswith(b'%PDF-'), response.text
    path.write_bytes(response.content)
    assert shutil.which('pdftotext')
    text = subprocess.run(['pdftotext', '-raw', str(path), '-'], check=True, capture_output=True, text=True).stdout
    return response.content, text


def test_real_json_reimport_and_v3_collision_remain_external_index_and_preserve_original_pdf(tmp_path):
    with TestClient(create_app(tmp_path / 'data', build=cad.build_geometry)) as client:
        login(client)
        response = client.post('/api/v1/projects', json={'template_id': 'blank'})
        assert response.status_code == 200
        original = response.json()
        url = f"/api/v1/projects/{original['id']}"
        corners = [[0, 0], [10, 0], [10, 8], [0, 8]]
        original = change(client, url, original, 'apply_design_changes', {
            'idempotency_key': 'origin-block', 'changes': [
                {'tool': 'create_sketch', 'arguments': {'sketch': {
                    'sketch_id': 'profile', 'name': '来源矩形', 'entities': [
                        {'entity_id': f'line{index}', 'type': 'line', 'start': start, 'end': corners[(index + 1) % 4]}
                        for index, start in enumerate(corners)],
                    'constraints': [{'kind': 'fixed', 'entity_ids': [f'line{index}']} for index in range(4)]}}},
                {'tool': 'create_feature', 'arguments': {'feature': {
                    'feature_id': 'block', 'name': '来源块体', 'type': 'extrude', 'depends_on': [],
                    'parameters': {'sketch_id': 'profile', 'length': 5, 'reverse': False}}}},
            ]})
        part = original['geometry']['parts'][0]
        reference = next(ref for ref in part['topology_refs'] if ref['kind'] == 'face'
                         and ref['source_status'] == 'unique' and ref['point_mm'] == [5, 4, 5])
        response = client.post(url + '/drawing-annotations', json={'expected_version': original['current_version'],
            'annotation': {'annotation_id': 'external-position', 'brep_part_id': part['part_id'],
                           'brep_reference_id': reference['reference_id'], 'brep_design_version': original['current_version'],
                           'kind': 'linear', 'value': .1, 'source_kind': 'user_instruction', 'source_reference': '原项目顶面位置'}})
        assert response.status_code == 200, response.text
        original = response.json()
        assert original['current_version'] == 3
        store = client.app.state.service.store
        old_step, original_shape = saved_shape(client, original)
        old_step_bytes = old_step.read_bytes()
        expected = cq.Workplane('XY').box(10, 8, 5, centered=False).val()
        original_material = [original_shape.cut(expected).Volume(), expected.cut(original_shape).Volume()]
        assert max(original_material) < 1e-6
        original_pdf, _ = pdf_text(client, original, tmp_path / 'original-current-v3.pdf')
        _, statuses = drawing._step_brep_annotation_pages(original, original_shape)
        assert statuses['external-position'] == '同版 STEP 唯一映射，已生成位置引线'
        document = client.get(url + '/export/json?version=3').json()
        latest_original = change(client, url, original, 'update_feature_parameters', {
            'feature_id': 'block', 'parameters': {'length': 7}})
        assert latest_original['current_version'] == 4
        saved = store.load_raw(original['id'])
        versions = store.versions(original['id'])
        current_step, _ = saved_shape(client, latest_original)
        current_step_bytes = current_step.read_bytes()
        current_pdf, _ = pdf_text(client, latest_original, tmp_path / 'original-current-v4.pdf')
        document['project']['features'][0]['created_at'] = '2026-11-04T02:00:00Z'
        response = client.post('/api/v1/projects/imports/json', json=document)
        assert response.status_code == 200, response.text
        imported = response.json()
        origin = {'project_id': original['id'], 'design_version': 3}
        assert imported['drawing_annotations'][0]['topology_origin'] == origin
        imported_url = f"/api/v1/projects/{imported['id']}"
        for height in (6, 5):
            imported = change(client, imported_url, imported, 'update_feature_parameters', {
                'feature_id': 'block', 'parameters': {'length': height}})
        assert imported['current_version'] == 3
        foreign = imported['drawing_annotations'][0]
        actual = next(ref for part in imported['geometry']['parts'] for ref in part['topology_refs']
                      if ref['reference_id'] == foreign['brep_reference_id'])
        assert foreign['brep_reference_id'] == original['drawing_annotations'][0]['brep_reference_id']
        assert actual['source_keys'] != [foreign['brep_source_key']] and foreign['topology_origin'] == origin
        _, imported_shape = saved_shape(client, imported)
        collision_material = [original_shape.cut(imported_shape).Volume(), imported_shape.cut(original_shape).Volume()]
        assert max(collision_material) < 1e-6
        pages, statuses = drawing._step_brep_annotation_pages(imported, imported_shape)
        _, foreign_text = pdf_text(client, imported, tmp_path / 'foreign-collision-v3.pdf')
        document = client.get(imported_url + '/export/json?version=3').json()
        response = client.post('/api/v1/projects/imports/json', json=document)
        assert response.status_code == 200, response.text
        repeated = response.json()
        assert repeated['current_version'] == 1 and repeated['drawing_annotations'][0]['topology_origin'] == origin
        assert repeated['drawing_annotations'][0]['brep_reference_id'] == foreign['brep_reference_id']
        _, repeated_shape = saved_shape(client, repeated)
        reimported_material = [original_shape.cut(repeated_shape).Volume(), repeated_shape.cut(original_shape).Volume()]
        assert max(reimported_material) < 1e-6
        repeated_pages, repeated_statuses = drawing._step_brep_annotation_pages(repeated, repeated_shape)
        _, repeated_text = pdf_text(client, repeated, tmp_path / 'foreign-reimport-v1.pdf')
        historical_pdf, _ = pdf_text(client, original, tmp_path / 'original-history-v3.pdf')
        preserved_pdf, _ = pdf_text(client, latest_original, tmp_path / 'original-preserved-current-v4.pdf')
        assert historical_pdf == original_pdf and old_step.read_bytes() == old_step_bytes
        assert preserved_pdf == current_pdf and current_step.read_bytes() == current_step_bytes
        assert store.load_raw(original['id']) == saved and store.versions(original['id']) == versions
        (tmp_path / 'foreign-origin-evidence.json').write_text(json.dumps({
            'original_project_id': original['id'], 'imported_project_id': imported['id'],
            'reimported_project_id': repeated['id'], 'origin': origin,
            'colliding_reference_id': foreign['brep_reference_id'], 'current_source_keys': actual['source_keys'],
            'original_source_key': foreign['brep_source_key'], 'original_history_pdf_equal': True,
            'original_current_pdf_equal': True, 'original_step_equal': True,
            'original_current_step_equal': True, 'original_project_versions_equal': True,
            'original_box_bidirectional_difference_mm3': original_material,
            'collision_bidirectional_difference_mm3': collision_material,
            'reimported_bidirectional_difference_mm3': reimported_material,
            'collision_projection_status': statuses, 'reimported_projection_status': repeated_statuses,
        }, indent=2) + '\n')
        assert pages == [] and statuses['external-position'] == external_status(origin)
        assert repeated_pages == [] and repeated_statuses['external-position'] == external_status(origin)
        assert original['id'] in ''.join(foreign_text.split()) and '外部来源项目' in foreign_text
        assert original['id'] in ''.join(repeated_text.split()) and '外部来源项目' in repeated_text
