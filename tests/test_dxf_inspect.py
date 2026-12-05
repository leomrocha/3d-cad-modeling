"""Independent geometry controls for the new DXF inspection branch."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from dxf_inspect import inspect,main,search
try:
    import ezdxf
    from ezdxf.math import Matrix44
except ImportError:ezdxf=None


@unittest.skipUnless(ezdxf,'Requires pinned native-reader ezdxf dependency')
class DrawingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.path=self.root/'drawing.dxf'
    def save(self,doc):doc.saveas(self.path);return self.path
    def test_units_curve_bulges_and_original_bytes_preserved(self):
        doc=ezdxf.new();doc.units=4;doc.modelspace().add_lwpolyline([(0,0,0),(10,0,1),(10,10,0)],format='xyb',close=True)
        self.save(doc);before=self.path.read_bytes();r=inspect(self.path)
        self.assertEqual(r['units']['label'],'mm');self.assertEqual(r['counts']['by_type'],{'LWPOLYLINE':1})
        self.assertTrue(r['entities'][0]['closed']);self.assertEqual(r['entities'][0]['vertices_xy_start_end_width_bulge'][1][-1],1)
        self.assertEqual(before,self.path.read_bytes())
    def test_nested_transform_and_layer_inheritance(self):
        doc=ezdxf.new();doc.layers.new('part');inner=doc.blocks.new('inner');inner.add_line((1,0),(2,0))
        outer=doc.blocks.new('outer');outer.add_blockref('inner',(0,3))
        doc.modelspace().add_blockref('outer',(10,0),dxfattribs={'rotation':90,'xscale':2,'yscale':2,'layer':'part'})
        r=inspect(self.save(doc),layers=['part']);line=next(e for e in r['entities'] if e['type']=='LINE')
        matrix=Matrix44([x for row in line['world_from_block_rows'] for x in row]);point=matrix.transform(line['source_attributes']['start'])
        self.assertAlmostEqual(point.x,4);self.assertAlmostEqual(point.y,2)
        self.assertEqual(line['effective_layer'],'part');self.assertTrue(line['selected']);self.assertEqual(len(line['occurrence_path']),4)
    def test_model_and_paper_spaces_remain_separate(self):
        doc=ezdxf.new();doc.modelspace().add_line((0,0),(1,1));doc.layouts.get('Layout1').add_circle((0,0),2)
        self.save(doc);self.assertEqual(inspect(self.path)['counts']['by_type'],{'LINE':1})
        self.assertEqual(inspect(self.path,space='Layout1')['counts']['by_type'],{'CIRCLE':1})
    def test_unitless_source_and_annotation_roles_are_retained(self):
        doc=ezdxf.new();doc.units=0;doc.modelspace().add_text('dimension note');r=inspect(self.save(doc))
        self.assertEqual(r['units']['state'],'NEEDS_UNIT_EVIDENCE');self.assertEqual(r['entities'][0]['role'],'annotation')
    def test_cyclic_block_is_reported_without_recursion(self):
        doc=ezdxf.new();block=doc.blocks.new('cycle');block.add_blockref('cycle',(0,0));doc.modelspace().add_blockref('cycle',(0,0))
        r=inspect(self.save(doc));self.assertEqual(r['issues'][0]['kind'],'cyclic_block');self.assertEqual(r['counts']['occurrences'],2)
    def test_explicit_limits_and_existing_outputs(self):
        doc=ezdxf.new();doc.modelspace().add_line((0,0),(1,1));doc.modelspace().add_line((1,0),(0,1));self.save(doc)
        with self.assertRaisesRegex(ValueError,'entity limit'):inspect(self.path,max_entities=1)
        with self.assertRaisesRegex(ValueError,'byte limit'):inspect(self.path,max_bytes=1)
        out=self.root/'protected.json';out.write_text('preserved');self.assertEqual(main([str(self.path),'--output',str(out)]),2);self.assertEqual(out.read_text(),'preserved')
    def test_array_occurrences_have_distinct_paths_and_offsets(self):
        doc=ezdxf.new();b=doc.blocks.new('p');b.add_line((0,0),(1,0))
        doc.modelspace().add_blockref('p',(0,0),dxfattribs={'row_count':2,'column_count':2,'row_spacing':3,'column_spacing':5})
        r=inspect(self.save(doc));lines=[e for e in r['entities'] if e['type']=='LINE'];self.assertEqual(len(lines),4)
        self.assertEqual(len({tuple(e['occurrence_path']) for e in lines}),4)
        self.assertEqual(sorted((e['world_from_block_rows'][3][0],e['world_from_block_rows'][3][1]) for e in lines),[(0,0),(0,3),(5,0),(5,3)])
    def test_large_array_stops_before_expansion(self):
        doc=ezdxf.new();b=doc.blocks.new('p');b.add_line((0,0),(1,0))
        doc.modelspace().add_blockref('p',(0,0),dxfattribs={'row_count':200,'column_count':200,'row_spacing':1,'column_spacing':1})
        with self.assertRaisesRegex(ValueError,'array exceeds'):inspect(self.save(doc),max_entities=10)


@unittest.skipUnless(ezdxf, 'Requires native ezdxf')
class LayoutSearchTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'drawing.dxf'
        self.doc = ezdxf.new()
        self.model = self.doc.modelspace()
        self.sheet = self.doc.layouts.get('Layout1')
        self.doc.layers.new('Exterior')
        self.doc.layers.new('Interior')
        window = self.doc.blocks.new('Window')
        self.nested = window.add_line((0, 0), (1, 1))
        self.doc.blocks.new('Screen')
        self.target = self.model.add_blockref(
            'Window', (0, 0), dxfattribs={'layer': 'Exterior', 'color': 1, 'rotation': 90}
        )
        self.linked_attribute = self.target.add_attrib('IDENTIFIER', 'Window 1')
        self.model.add_blockref('Screen', (1, 1), dxfattribs={'layer': 'Exterior', 'color': 1})
        self.model.add_blockref('Window', (2, 2), dxfattribs={'layer': 'Interior', 'color': 1})
        self.model.add_blockref('Window', (3, 3), dxfattribs={'layer': 'Exterior'})
        self.other_layout = self.sheet.add_blockref(
            'Window', (4, 4), dxfattribs={'layer': 'Exterior', 'color': 1}
        )
        self.doc.saveas(self.path)

    def test_combines_native_filters_without_inventory_or_source_writes(self):
        original = self.path.read_bytes()
        with patch('dxf_inspect.observe_file', side_effect=AssertionError('unexpected inventory hash')):
            result = search(self.path, 'model', entity_type='insert', layer='exterior',
                            block='window', attributes=[('color', '1'), ('rotation', '90.0')])
        self.assertEqual(result, {'state': 'SEARCHED', 'space': 'Model', 'entities': [{
            'lookup_handle': self.target.dxf.handle,
            'type': 'INSERT',
            'source_layer': 'Exterior',
            'block_name': 'Window',
            'source_attributes': {'color': 1, 'rotation': 90.0},
        }]})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(search(self.path, 'Model', block='Window',
                                attributes=[('color', '256')])['entities'], [])
        self.assertEqual(search(self.path, 'Layout1', entity_type='LINE')['entities'], [])

    def test_handle_preserves_layout_membership_without_iterating_the_layout(self):
        parsed = ezdxf.readfile(self.path)
        nested_handles = [self.other_layout.dxf.handle, self.nested.dxf.handle,
                          self.linked_attribute.dxf.handle, self.target.seqend.dxf.handle,
                          self.model.block_record.block.dxf.handle,
                          self.model.block_record.endblk.dxf.handle, 'FFFF']
        with patch('ezdxf.readfile', return_value=parsed), patch.object(
            type(self.model), '__iter__', side_effect=AssertionError('unexpected layout iteration')
        ):
            match, = search(self.path, 'Model', handle=self.target.dxf.handle.lower(),
                            block='window')['entities']
            self.assertEqual(match['lookup_handle'], self.target.dxf.handle)
            self.assertEqual(search(self.path, 'Model', handle=self.target.dxf.handle,
                                    layer='Interior')['entities'], [])
            for handle in nested_handles:
                with self.subTest(handle=handle):
                    self.assertEqual(search(self.path, 'Model', handle=handle)['entities'], [])

    def test_search_cli_uses_stdout_and_requires_a_layout(self):
        output = StringIO()
        with redirect_stdout(output):
            status = main(['--search', str(self.path), '--space', 'Layout1', '--attribute',
                           'insert', '[4.0,4.0,0.0]'])
        self.assertEqual(status, 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result['space'], 'Layout1')
        self.assertEqual([row['lookup_handle'] for row in result['entities']],
                         [self.other_layout.dxf.handle])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with self.assertRaisesRegex(ValueError, 'layout name is required'):
            search(self.path, '')
        output = StringIO()
        with redirect_stdout(output):
            status = main(['--search', str(self.path), '--space', 'missing'])
        self.assertEqual(status, 2)
        self.assertEqual(json.loads(output.getvalue())['state'], 'FAILED')

    def test_inventory_cli_preserves_nested_occurrences(self):
        inventory = self.path.with_suffix('.json')
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(main([str(self.path), '--output', str(inventory)]), 0)
        self.assertEqual(json.loads(output.getvalue())['state'], 'INVENTORIED')
        rows = json.loads(inventory.read_text())['entities']
        paths = {tuple(row['occurrence_path']) for row in rows if row['type'] == 'LINE'}
        self.assertIn(('Model', self.target.dxf.handle, self.nested.dxf.handle), paths)
        self.assertEqual(len(paths), 3)

    def test_custom_graphic_search_uses_native_graphic_properties(self):
        self.doc.layers.new('Façade')
        self.target.dxf.layer = 'Façade'
        plain = self.model.add_polyline2d([(0, 0), (1, 1)])
        self.doc.saveas(self.path)
        source = self.path.read_text(encoding='utf-8')
        entity_marker = '\n  0\nINSERT\n'
        start = source.index(entity_marker, source.index('\n  2\nENTITIES\n'))
        end = source.index('\n  0\n', start + len(entity_marker))
        graphic = source[start:end].replace(entity_marker, '\n  0\nCUSTOM_WALL\n', 1)
        graphic = graphic.replace('AcDbBlockReference', 'CustomWall')
        self.path.write_text(source[:start] + graphic + source[end:], encoding='utf-8')

        custom = {'lookup_handle': self.target.dxf.handle, 'source_handle': self.target.dxf.handle,
                  'type': 'CUSTOM_WALL', 'source_layer': 'Façade', 'source_attributes': {'color': 1}}
        self.assertEqual(search(self.path, 'Model', layer='Façade',
                                attributes=[('color', '1')])['entities'], [custom])
        self.assertEqual(search(self.path, 'Model', handle=self.target.dxf.handle,
                                attributes=[('color', '1')])['entities'], [custom])
        self.assertEqual(search(self.path, 'Layout1', handle=self.target.dxf.handle)['entities'], [])
        self.assertEqual([row['lookup_handle'] for row in search(self.path, 'Model', layer='0')['entities']],
                         [plain.dxf.handle])

        parsed = ezdxf.readfile(self.path)
        record = parsed.objects.add_xrecord(owner=parsed.modelspace().layout_key)
        with patch('ezdxf.readfile', return_value=parsed):
            self.assertEqual(search(self.path, 'Model', handle=record.dxf.handle)['entities'], [])

    def test_r12_handle_free_entity_has_a_lookup_handle_only(self):
        doc = ezdxf.new('R12')
        doc.modelspace().add_line((0, 0), (1, 1))
        doc.header['$HANDLING'] = 0
        doc.saveas(self.path)
        line_tags = self.path.read_text().split('\n  0\nLINE\n', 1)[1].split('\n  0\n', 1)[0].splitlines()
        self.assertNotIn('  5', line_tags[::2])
        lookup_handle = ezdxf.readfile(self.path).modelspace().query('LINE').first.dxf.handle
        expected = [{'lookup_handle': lookup_handle, 'type': 'LINE', 'source_layer': '0'}]
        self.assertEqual(search(self.path, 'Model', entity_type='LINE')['entities'], expected)
        self.assertEqual(search(self.path, 'Model', handle=lookup_handle)['entities'], expected)
        self.assertEqual(search(self.path, 'Model', attributes=[('handle', lookup_handle)])['entities'], [])

    def test_attribute_numeric_equality_preserves_text_and_boolean_types(self):
        text = self.model.add_text('90')
        self.doc.saveas(self.path)
        output = StringIO()
        with redirect_stdout(output):
            status = main(['--search', str(self.path), '--space', 'Model', '--attribute', 'rotation', '90'])
        self.assertEqual(status, 0)
        match, = json.loads(output.getvalue())['entities']
        self.assertEqual(match['lookup_handle'], self.target.dxf.handle)
        self.assertEqual(match['source_attributes'], {'rotation': 90.0})
        self.assertEqual(search(self.path, 'Model', attributes=[('color', 'true')])['entities'], [])
        self.assertEqual(search(self.path, 'Model', attributes=[('text', '90.0')])['entities'], [])
        text_match, = search(self.path, 'Model', attributes=[('text', '90')])['entities']
        self.assertEqual(text_match['lookup_handle'], text.dxf.handle)


if __name__=='__main__':unittest.main()
