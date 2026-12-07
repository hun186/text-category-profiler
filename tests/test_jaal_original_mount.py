"""Original Jaal preserved under same-port WSGI, with explicit lazy activation."""
import json
import os
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class OriginalJaalMountTests(unittest.TestCase):
    def test_class_table_ct_uses_exact_ids_blank_and_absent_fallback(self):
        from tempfile import TemporaryDirectory
        from BertScript.jaal_original_mount import _class_table_labels_for_nodes

        # Actual canonical ClassTable path; never a hard-coded sample map.
        actual = _class_table_labels_for_nodes(["AI Action Plan", "not-existing"])
        self.assertEqual(actual, {"AI Action Plan": "AI行動計劃"})

        with TemporaryDirectory() as directory:
            table = Path(directory) / "ClassTable.csv"
            table.write_text(
                "ClassLabel,CT,Explanation,Notes\n"
                "A,中文甲,,\n"
                "B,, ,\n"
                "C,  , ,\n"
                "D,未選入,,\n",
                encoding="utf-8-sig",
            )
            result = _class_table_labels_for_nodes(
                ["A", "B", "C", "missing"], path=table
            )
            self.assertEqual(result, {"A": "中文甲"})
            table.write_text("ClassLabel,WrongHeader\nA,Z\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ClassTable CSV"):
                _class_table_labels_for_nodes(["A"], path=table)

    def setUp(self):
        # Exercise explicit four-mode rollback under the new released Jaal
        # pin, including real original Jaal callbacks and same-port mount.
        old_mode = mock.patch.dict(
            os.environ, {"JAAL_STAGE4_COMMUNITY_CANDIDATE": "0"}
        )
        old_mode.start()
        self.addCleanup(old_mode.stop)
        try:
            import dash
            import jaal
            import pandas
            import flask
            import werkzeug
            import dash_bootstrap_components
        except ImportError as exc:
            self.skipTest(f"Optional original Jaal integration dependencies absent: {exc}")

    def test_main_page_draws_no_jaal_app_or_iframe(self):
        from BertScript import jaal_original_panel as panel
        from dash import Dash
        with mock.patch.object(panel.router, "_build_app",
                               side_effect=AssertionError("Jaal eagerly built")):
            app = Dash(__name__)
            result = panel.build_original_jaal_panel()
            app.layout = result
        rendered = str(result)
        self.assertIn("Jaal 進階檢視器", rendered)
        self.assertIn("載入 Jaal", rendered)
        self.assertNotIn("原版 Jaal", rendered)
        self.assertIn("JaalOriginalRoot", rendered)
        self.assertIn("JaalOriginalLargeConsent", rendered)
        self.assertIn("JaalOriginalFrame", rendered)
        self.assertNotIn("Iframe(", rendered)
        self.assertNotIn("src='http://", rendered)
        self.assertNotIn("src=\"http://", rendered)

    def test_root_label_and_input_share_compact_responsive_toolbar_row(self):
        """The root selector must not monopolize an entire desktop row."""
        from dash import Dash
        from BertScript.jaal_original_panel import build_original_jaal_panel

        app = Dash(__name__)
        app.layout = build_original_jaal_panel()
        response = app.server.test_client().get("/_dash-layout")
        self.assertEqual(response.status_code, 200)
        layout = response.get_json()

        def walk(node):
            if isinstance(node, dict):
                yield node
                for value in node.values():
                    yield from walk(value)
            elif isinstance(node, list):
                for child in node:
                    yield from walk(child)

        row = next(
            component for component in walk(layout)
            if component.get("type") == "Div"
            and isinstance(component.get("props", {}).get("children"), list)
            and any(
                isinstance(child, dict)
                and child.get("props", {}).get("id") == "JaalOriginalRoot"
                for child in component["props"]["children"]
            )
        )
        children = row["props"]["children"]
        self.assertEqual([child["type"] for child in children],
                         ["Label", "Dropdown", "Button"])
        label, text_input, button = children
        self.assertEqual(label["props"]["children"],
                         "根類別（英文 ClassLabel）：")
        self.assertEqual(label["props"]["htmlFor"], "JaalOriginalRoot")
        self.assertEqual(text_input["props"]["id"], "JaalOriginalRoot")
        self.assertEqual(text_input["props"]["value"], "TW Affairs")
        self.assertTrue(text_input["props"]["searchable"])
        self.assertFalse(text_input["props"]["clearable"])
        self.assertEqual(text_input["props"]["options"],
                         [{"label": "TW Affairs", "value": "TW Affairs"}])
        self.assertEqual(text_input["props"]["style"]["width"], "320px")
        self.assertEqual(text_input["props"]["style"]["maxWidth"], "100%")
        self.assertEqual(text_input["props"]["style"]["flex"], "0 1 320px")
        self.assertEqual(button["props"]["id"], "btn_JaalOriginalLoad")
        status = next(
            component for component in walk(layout)
            if component.get("props", {}).get("id") == "JaalOriginalStatus"
        )
        self.assertEqual(status["props"]["children"], "尚未載入 Jaal")
        self.assertEqual(status["props"]["role"], "status")
        self.assertEqual(row["props"]["style"]["display"], "flex")
        self.assertEqual(row["props"]["style"]["flexWrap"], "wrap")

    def test_root_dropdown_suggests_real_taxonomy_nodes_with_keyword_filter(self):
        from dash import Dash
        from BertScript import jaal_original_panel as panel
        from ClassesTree.Visualization.embedded_tree import load_graph

        edges, nodes, _ = load_graph()
        self.assertIn("TW Affairs", nodes)
        self.assertTrue(edges)
        all_options = panel.root_search_options(
            "tw", "TW Affairs", nodes
        )
        self.assertTrue(any(item["value"] == "TW Affairs"
                            for item in all_options))
        self.assertLessEqual(len(all_options), panel.ROOT_SUGGESTION_LIMIT)
        self.assertTrue(all(
            "tw" in item["label"].casefold() for item in all_options
        ))
        rare = panel.root_search_options(
            "not-present-in-taxonomy", "TW Affairs", nodes
        )
        self.assertEqual(rare, [{"label": "TW Affairs", "value": "TW Affairs"}])
        self.assertEqual(panel.root_search_options(
            "politics", "TW Affairs", nodes, limit=2
        )[0]["value"], "TW Affairs")
        self.assertEqual(panel.root_search_options(
            "", "TW Affairs", nodes, limit=5
        )[0]["value"], "TW Affairs")
        self.assertTrue(panel.root_search_options(
            "a", None, nodes, limit=5
        ))

        app = Dash(__name__)
        app.layout = panel.build_original_jaal_panel()
        panel.register_original_jaal(app)
        dependencies = app.server.test_client().get(
            "/_dash-dependencies"
        ).get_json()
        dropdown = [
            d for d in dependencies
            if d["output"] == "JaalOriginalRoot.options"
        ]
        self.assertEqual(len(dropdown), 1)
        self.assertEqual(dropdown[0]["inputs"],
                         [{"id": "JaalOriginalRoot", "property": "search_value"}])
        self.assertEqual(dropdown[0]["state"],
                         [{"id": "JaalOriginalRoot", "property": "value"}])
        # No Jaal child graph is instantiated simply by registering options.
        self.assertEqual(panel.router._apps, {})

    def test_lazy_same_port_wsgimount_with_dynamic_callback_paths(self):
        from flask import Flask
        from werkzeug.test import Client
        from werkzeug.wrappers import Response
        from BertScript.jaal_original_mount import OriginalJaalRouter
        from jaal import Jaal
        import pandas as pd

        server = Flask(__name__)

        @server.route("/")
        def hello():
            return "main-dash-still-alive"

        created = []

        def make_small_original_app(root, prefix):
            created.append((root, prefix))
            edges = pd.DataFrame([("A", "CN Intelligence And Espionage Against TW"),
                                  ("CN Intelligence And Espionage Against TW", "TW Affairs")],
                                 columns=["from", "to"])
            nodes = pd.DataFrame([
                ("A", 1), ("CN Intelligence And Espionage Against TW", 2),
                ("TW Affairs", 3),
            ], columns=["id", "depth"])
            from ClassesTree.Visualization.jaal.label_format import (
                prepare_embedded_jaal_nodes, search_full_classlabel,
            )
            nodes = prepare_embedded_jaal_nodes(nodes)
            from BertScript.jaal_original_mount import (
                prefix_original_jaal, enable_embedded_jaal_global_node_shapes,
            )
            original_jaal = Jaal(edges, nodes)
            original_jaal._callback_search_graph = search_full_classlabel
            enable_embedded_jaal_global_node_shapes(original_jaal)
            app = original_jaal.create(directed=True,
                                       vis_opts={"height": "600px"})
            return prefix_original_jaal(app, prefix)

        router = OriginalJaalRouter(build_app=make_small_original_app)
        router.mount(server)
        router.mount(server)
        with mock.patch(
            "BertScript.jaal_original_mount.subtree_stats",
            return_value={"root": "A", "nodes": 3, "edges": 2},
        ):
            url, stats = router.prepare("A")
        self.assertEqual(len(created), 0, "must not create Jaal on prepare")
        self.assertEqual(stats["nodes"], 3)
        client = Client(server.wsgi_app, Response)
        self.assertEqual(client.get("/").data, b"main-dash-still-alive")
        self.assertEqual(client.get("/jaal-original/not-registered/").status_code, 404)
        response = client.get(url)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True)[:250])
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0], ("A", url))
        self.assertIn(url, response.get_data(as_text=True),
                      "Dash resource prefixes must remain same-origin and mounted")
        # The child app serves its own bounded, same-origin auto-height script;
        # no external CDN, graph rebuild, or second port is involved.
        size_js = url + "assets/15.jaal_embedded_autoheight.js"
        self.assertIn(size_js, response.get_data(as_text=True))
        size_response = client.get(size_js)
        self.assertEqual(size_response.status_code, 200)
        script = size_response.get_data(as_text=True)
        self.assertIn('getElementById("jaal-original-content")', script)
        self.assertIn('classList.contains("jaal-original-iframe")', script)
        self.assertIn("ResizeObserver", script)
        self.assertIn("1600", script)
        self.assertNotIn("network.fit(", script)
        # The iframe must not rely exclusively on a remotely hosted Bootstrap
        # stylesheet. Without its 25/75% grid, Jaal's UI and graph spill out.
        local_css = url + "assets/bootstrap@5.3.1/bootstrap.min.css"
        self.assertIn(local_css, response.get_data(as_text=True))
        css_response = client.get(local_css)
        self.assertEqual(css_response.status_code, 200)
        self.assertIn(b".row{", css_response.data)
        self.assertIn(b".col-9{", css_response.data)
        layout = client.get(url + "_dash-layout")
        callbacks = client.get(url + "_dash-dependencies")
        self.assertEqual(layout.status_code, 200, layout.get_data(as_text=True)[:300])
        self.assertEqual(callbacks.status_code, 200, callbacks.get_data(as_text=True)[:300])
        tree = json.loads(layout.get_data(as_text=True))
        elements = []

        def collect(item):
            if isinstance(item, dict):
                if "props" in item:
                    elements.append(item)
                for child in item.values():
                    collect(child)
            elif isinstance(item, list):
                for child in item:
                    collect(child)

        collect(tree)
        logo = [
            item["props"] for item in elements
            if item.get("type") == "Img"
            and str(item["props"].get("src", "")).startswith("data:image/png;base64,")
        ]
        self.assertEqual(len(logo), 1)
        self.assertEqual(logo[0]["width"], 80)
        self.assertEqual(logo[0]["style"]["width"], "80px")
        self.assertEqual(logo[0]["style"]["height"], "auto")
        network = [
            item["props"] for item in elements
            if item["props"].get("id") == "graph"
        ]
        self.assertEqual(len(network), 1)
        self.assertEqual(network[0]["options"]["height"], "600px")
        self.assertEqual(network[0]["options"]["nodes"]["shape"], "dot")
        self.assertTrue(all("shape" not in n for n in network[0]["data"]["nodes"]))
        self.assertNotIn("hierarchical", network[0]["options"].get("layout", {}))
        # Real Jaal/visdcc must preserve explicit newline-bearing display
        # labels in the HTTP Dash layout, not merely advertise options.
        node_payload = network[0]["data"]["nodes"]
        long_node = next(item for item in node_payload if item["id"] ==
                         "CN Intelligence And Espionage Against TW")
        self.assertIn(chr(10), long_node["label"])
        self.assertEqual(long_node["title"], long_node["id"])
        self.assertEqual(long_node["id"], "CN Intelligence And Espionage Against TW")
        self.assertTrue(any(item["id"] == "TW Affairs" and
                            item["label"] == "TW Affairs" for item in node_payload))
        # Exercise actual upstream Jaal Search callback through mounted
        # Dash HTTP, with a full phrase that spans explicit line breaks.
        deps = json.loads(client.get(url + "_dash-dependencies").get_data(as_text=True))
        # In addition to server graph.data, a clientside callback must
        # update the *actually rendered* visdcc DataSet (graph.run).
        canvas = [d for d in deps if d["output"] == "graph.run"]
        self.assertEqual(len(canvas), 1)
        self.assertTrue(canvas[0]["clientside_function"])
        self.assertEqual(canvas[0]["clientside_function"]["namespace"],
                         "stage4_jaal_viewport")
        self.assertEqual(canvas[0]["clientside_function"]["function_name"],
                         "project_and_capture")
        self.assertEqual(
            {v["id"] for v in canvas[0]["inputs"]},
            {"graph", "jaal-original-layout-mode",
             "jaal-original-chinese-labels", "jaal-original-ct-translations"},
        )
        # Runtime is sourced only from the installed external Jaal package; both scripts
        # must be explicitly referenced in the returned child HTML, not
        # merely reachable as standalone Flask routes.
        html_body = response.get_data(as_text=True)
        self.assertIn(url + "assets/16.jaal_visible_labels.js", html_body)
        self.assertIn(url + "assets/17.jaal_structural_collapse.js", html_body)
        runtime_js = client.get(url + "assets/16.jaal_visible_labels.js")
        self.assertEqual(runtime_js.status_code, 200)
        self.assertIn("this.nn", runtime_js.get_data(as_text=True))
        structural_js = client.get(url + "assets/17.jaal_structural_collapse.js")
        self.assertEqual(structural_js.status_code, 200)
        self.assertIn("uniqueDescendants", structural_js.get_data(as_text=True))
        fit = [d for d in deps if d["output"] == "jaal-original-fit-status.children"]
        self.assertEqual(len(fit), 1)
        self.assertEqual(fit[0]["clientside_function"]["namespace"], "stage4_jaal_viewport")
        self.assertEqual(fit[0]["clientside_function"]["function_name"], "fit")
        self.assertEqual(fit[0]["inputs"], [{"id": "jaal-original-fit-view", "property": "n_clicks"}])
        self.assertNotIn("jaal-original-fit-view", str(canvas))
        asset = client.get(url + "assets/19.stage4_jaal_viewport.js")
        self.assertEqual(asset.status_code, 200)
        self.assertIn(b"project_and_capture", asset.data)
        search_dep = next(d for d in deps if "graph.data" in d["output"])
        self.assertTrue(any(inp["id"] == "search_graph" for inp in search_dep["inputs"]))
        for search_term in ("CN Intelligence And Espionage Against TW",
                            "Intelligence And Espionage", "Against TW"):
            response = client.post(
                url + "_dash-update-component",
                json={
                    "output": search_dep["output"],
                    "outputs": [
                        {"id": "graph", "property": "data"},
                        {"id": "color-legend-popup", "property": "children"},
                    ],
                    "inputs": [
                        {"id": inp["id"], "property": inp["property"],
                         "value": search_term if inp["id"] == "search_graph"
                         else None}
                        for inp in search_dep["inputs"]
                    ],
                    "state": [
                        {"id": "graph", "property": "data", "value": network[0]["data"]}
                    ],
                    "changedPropIds": ["search_graph.value"],
                },
            )
            self.assertEqual(response.status_code, 200,
                             response.get_data(as_text=True)[:500])
            result_nodes = response.get_json()["response"]["graph"]["data"]["nodes"]
            matched = next(n for n in result_nodes if n["id"] ==
                           "CN Intelligence And Espionage Against TW")
            self.assertFalse(matched["hidden"], search_term)
            self.assertTrue(all(n["hidden"] for n in result_nodes
                                if n["id"] != matched["id"]))
            self.assertIn(chr(10), matched["label"])
        components_by_id = {
            item["props"]["id"]: item for item in elements
            if isinstance(item["props"].get("id"), str)
        }
        self.assertIn("jaal-original-chinese-labels", components_by_id)
        language = components_by_id["jaal-original-chinese-labels"]["props"]
        self.assertEqual(language["value"], [], "English is the default")
        self.assertEqual(language["options"][0]["value"], "zh")
        self.assertIn("jaal-original-ct-translations", components_by_id)
        translation = components_by_id["jaal-original-ct-translations"]["props"]
        self.assertEqual(translation["storage_type"], "memory")
        self.assertTrue(set(translation["data"]).issubset(
            {node["id"] for node in node_payload}
        ), "The browser gets translations only for the loaded subtree")
        self.assertTrue(all(v.strip() for v in translation["data"].values()))
        self.assertIn("jaal-original-content", components_by_id)
        self.assertEqual(components_by_id["jaal-original-content"]["type"], "Div")
        # Upstream Jaal's two top-level dbc.Rows are not inside a Bootstrap
        # .container. Standard negative row gutters overflow the iframe by
        # a few pixels, triggering a horizontal *and then* vertical scrollbar.
        # g-0 fixes geometry, rather than clipping true overflow.
        jaal_root = components_by_id["jaal-original-content"]["props"]["children"]
        self.assertEqual(jaal_root["type"], "Div")
        outer_rows = jaal_root["props"]["children"]
        self.assertEqual(len(outer_rows), 2)
        for row in outer_rows:
            self.assertEqual(row["type"], "Row")
            self.assertIn("g-0", row["props"]["className"].split())
        # Bootstrap minifies these as grouped selectors, not ".g-0{".
        # Both horizontal and vertical gutter variables must be zero.
        self.assertIn(b".g-0,.gx-0{--bs-gutter-x:0", css_response.data)
        self.assertIn(b".g-0,.gy-0{--bs-gutter-y:0", css_response.data)
        sidebar = components_by_id["jaal-original-settings-column"]
        graph_column = components_by_id["jaal-original-graph-column"]
        toggle = components_by_id["jaal-original-sidebar-toggle"]
        mode = components_by_id["jaal-original-layout-mode"]["props"]
        self.assertEqual(mode["value"], "network")
        restore_timer = components_by_id["jaal-original-physics-restore"]["props"]
        self.assertTrue(restore_timer["disabled"])
        self.assertEqual(restore_timer["interval"], 300)
        self.assertEqual(mode["options"], [
            {"label": "網狀（全展開）", "value": "network"},
            {"label": "網狀（收攏）", "value": "network-collapsed"},
            {"label": "階層（全展開）", "value": "hierarchical"},
            {"label": "階層（收攏）", "value": "hierarchical-collapsed"},
        ])
        self.assertIn("jaal-original-layout-mode",
                      json.dumps(graph_column, ensure_ascii=False))
        self.assertIn("jaal-original-hierarchy-hint",
                      json.dumps(graph_column, ensure_ascii=False))
        self.assertIn("jaal-original-label-revision",
                      json.dumps(graph_column, ensure_ascii=False))
        self.assertIn("canvas-multiline-v4",
                      json.dumps(graph_column, ensure_ascii=False))
        self.assertNotIn("jaal-original-layout-mode",
                         json.dumps(sidebar, ensure_ascii=False))
        self.assertEqual(sidebar["props"]["width"], 3)
        # Upstream Jaal vertically centers the shorter settings card; the
        # embedded view must start at row top even when sections are hidden.
        self.assertEqual(sidebar["props"]["style"]["align-items"], "flex-start")
        self.assertEqual(graph_column["props"]["width"], 9)
        self.assertIn("收合左側設定", toggle["props"]["children"])
        self.assertEqual(toggle["props"]["n_clicks"], 0)
        self.assertIn("aria-label", toggle["props"])
        fit_button = components_by_id["jaal-original-fit-view"]["props"]
        self.assertEqual(fit_button["n_clicks"], 0)
        self.assertIn("aria-label", fit_button)
        self.assertIn("jaal-original-fit-view", json.dumps(graph_column, ensure_ascii=False))
        self.assertNotIn("jaal-original-fit-view", json.dumps(sidebar, ensure_ascii=False))
        # The toggle stays in the graph column even when sidebar is hidden.
        self.assertIn("jaal-original-sidebar-toggle", json.dumps(graph_column,
                          ensure_ascii=False))
        self.assertNotIn("jaal-original-sidebar-toggle", json.dumps(sidebar,
                          ensure_ascii=False))
        serialized = callbacks.get_data(as_text=True)
        dependencies = json.loads(serialized)
        sidebar_callback = [
            dep for dep in dependencies
            if "jaal-original-settings-column.style" in dep["output"]
            and "jaal-original-graph-column.width" in dep["output"]
        ]
        self.assertEqual(len(sidebar_callback), 1)
        # The new options callback must not compete with Jaal's existing
        # Search/Filter/Color/Size callback for graph.data.
        graph_option_callbacks = [
            dep for dep in dependencies
            if "graph.options" in dep["output"]
            and "jaal-original-physics-restore.disabled" in dep["output"]
        ]
        self.assertEqual(len(graph_option_callbacks), 1)
        self.assertTrue(any(
            item["id"] == "jaal-original-layout-mode"
            and item["property"] == "value"
            for item in graph_option_callbacks[0]["inputs"]
        ))
        self.assertTrue(any("graph.data" in dep["output"]
                            for dep in dependencies))
        self.assertTrue(any("jaal-original-sidebar-toggle" in str(dep)
                            for dep in dependencies))
        self.assertTrue(any(
            dep["output"] == "jaal-original-sidebar-toggle.title"
            for dep in dependencies
        ))
        self.assertFalse(any(
            "graph.data" in dep["output"] and
            "jaal-original-sidebar-toggle" in str(dep)
            for dep in dependencies
        ))
        # Exercise the *real* mounted Dash multi-output HTTP callback; a
        # collapsed panel should give the graph all 12 Bootstrap columns.
        for clicks, expected_width, expected_display, expected_text in (
            (1, 12, "none", "展開左側設定"),
            (2, 9, "flex", "收合左側設定"),
        ):
            result = client.post(
                url + "_dash-update-component",
                json={
                    "output": sidebar_callback[0]["output"],
                    "outputs": [
                        {"id": "jaal-original-settings-column", "property": "style"},
                        {"id": "jaal-original-graph-column", "property": "width"},
                        {"id": "jaal-original-sidebar-toggle", "property": "children"},
                    ],
                    "inputs": [{"id": "jaal-original-sidebar-toggle",
                                "property": "n_clicks", "value": clicks}],
                    "state": [],
                    "changedPropIds": ["jaal-original-sidebar-toggle.n_clicks"],
                },
            )
            self.assertEqual(result.status_code, 200,
                             result.get_data(as_text=True)[:400])
            changed = result.get_json()["response"]
            self.assertEqual(changed["jaal-original-settings-column"]["style"]["display"],
                             expected_display)
            if expected_display == "flex":
                self.assertEqual(
                    changed["jaal-original-settings-column"]["style"]["alignItems"],
                    "flex-start",
                )
            self.assertEqual(changed["jaal-original-graph-column"]["width"],
                             expected_width)
            self.assertIn(expected_text,
                          changed["jaal-original-sidebar-toggle"]["children"])
        baseline_options = network[0]["options"]
        for choice in ("hierarchical", "hierarchical-collapsed", "network", "network-collapsed"):
            result = client.post(
                url + "_dash-update-component",
                json={
                    "output": graph_option_callbacks[0]["output"],
                    "outputs": [
                        {"id": "graph", "property": "options"},
                        {"id": "jaal-original-physics-restore",
                         "property": "disabled"},
                    ],
                    "inputs": [
                        {"id": "jaal-original-layout-mode",
                         "property": "value", "value": choice},
                        {"id": "jaal-original-physics-restore",
                         "property": "n_intervals", "value": 0},
                    ],
                    "state": [],
                    "changedPropIds": ["jaal-original-layout-mode.value"],
                },
            )
            self.assertEqual(result.status_code, 200,
                             result.get_data(as_text=True)[:450])
            changed_mode = result.get_json()["response"]
            self.assertEqual(
                changed_mode["jaal-original-physics-restore"]["disabled"],
                choice.startswith("hierarchical"),
            )
            options = changed_mode["graph"]["options"]
            if choice.startswith("hierarchical"):
                self.assertEqual(options["layout"]["hierarchical"]["direction"], "UD")
                self.assertEqual(options["layout"]["hierarchical"]["sortMethod"],
                                 "directed")
                self.assertEqual(options["layout"]["hierarchical"]["nodeSpacing"], 285)
                self.assertEqual(options["layout"]["hierarchical"]["treeSpacing"], 370)
                self.assertEqual(options["layout"]["hierarchical"]["levelSeparation"], 260)
                self.assertEqual(options["nodes"]["shape"], "box")
                self.assertEqual(options["nodes"]["widthConstraint"], {"maximum": 178})
                self.assertEqual(options["nodes"]["margin"], 12)
                self.assertFalse(options["physics"]["enabled"])
                self.assertTrue(options["edges"]["arrows"]["to"])
                self.assertEqual(options["height"], "600px")
            else:
                self.assertFalse(options["layout"]["hierarchical"]["enabled"])
                if choice == "network-collapsed":
                    self.assertEqual(options["nodes"]["shape"], "box")
                    self.assertEqual(options["nodes"]["widthConstraint"], {"maximum": 178})
                    self.assertEqual(options["nodes"]["margin"], 10)
                else:
                    self.assertEqual(options["nodes"]["shape"], "dot")
                    self.assertFalse(options["nodes"]["widthConstraint"])
                    self.assertEqual(options["nodes"]["margin"], 0)
                self.assertTrue(options["physics"]["enabled"])
                self.assertEqual(options["physics"]["stabilization"],
                                 baseline_options["physics"]["stabilization"])
                self.assertEqual(options["edges"]["smooth"]["type"], "dynamic")
                self.assertEqual(options["edges"]["smooth"]["forceDirection"], "none")
                self.assertEqual(options["edges"]["arrows"],
                                 baseline_options["edges"]["arrows"])
                self.assertEqual(options["height"], baseline_options["height"])
                self.assertEqual(options["interaction"], baseline_options["interaction"])
        # The vis.js layout engine may restore physics=false from its own
        # hierarchy backup AFTER the first setOptions() call. The timer sends
        # a separate second update to restore physics after that transition.
        tick = client.post(
            url + "_dash-update-component",
            json={
                "output": graph_option_callbacks[0]["output"],
                "outputs": [
                    {"id": "graph", "property": "options"},
                    {"id": "jaal-original-physics-restore", "property": "disabled"},
                ],
                "inputs": [
                    {"id": "jaal-original-layout-mode",
                     "property": "value", "value": "network"},
                    {"id": "jaal-original-physics-restore",
                     "property": "n_intervals", "value": 1},
                ],
                "state": [],
                "changedPropIds": ["jaal-original-physics-restore.n_intervals"],
            },
        )
        self.assertEqual(tick.status_code, 200,
                         tick.get_data(as_text=True)[:450])
        ticks = tick.get_json()["response"]
        restored_options = ticks["graph"]["options"]
        self.assertTrue(restored_options["physics"]["enabled"])
        self.assertEqual(restored_options["edges"]["smooth"]["type"], "dynamic")
        self.assertEqual(restored_options["edges"]["smooth"]["forceDirection"], "none")
        self.assertEqual(restored_options["edges"]["smooth"]["roundness"], 0.5)
        self.assertTrue(ticks["jaal-original-physics-restore"]["disabled"])
        self.assertFalse(restored_options["nodes"]["widthConstraint"])
        # Racing mode changes cannot re-enable physics in hierarchy mode.
        raced = client.post(
            url + "_dash-update-component",
            json={
                "output": graph_option_callbacks[0]["output"],
                "outputs": [
                    {"id": "graph", "property": "options"},
                    {"id": "jaal-original-physics-restore", "property": "disabled"},
                ],
                "inputs": [
                    {"id": "jaal-original-layout-mode",
                     "property": "value", "value": "hierarchical"},
                    {"id": "jaal-original-physics-restore",
                     "property": "n_intervals", "value": 2},
                ],
                "state": [],
                "changedPropIds": ["jaal-original-physics-restore.n_intervals"],
            },
        )
        self.assertEqual(raced.status_code, 200)
        self.assertNotIn("graph", raced.get_json()["response"])
        self.assertTrue(
            raced.get_json()["response"]["jaal-original-physics-restore"]["disabled"]
        )
        self.assertEqual(len(created), 1, "mode toggle must reuse mounted Jaal")
        self.assertEqual(len(created), 1, "toggle must reuse mounted Jaal")
        # Graph data and all original user settings remain in the same tree.
        self.assertEqual(
            json.loads(client.get(url + "_dash-layout").get_data(as_text=True)),
            tree,
        )
        for original_control in ("search_graph", "filter_nodes", "filter_edges",
                                 "color_nodes", "color_edges",
                                 "size_nodes", "size_edges"):
            self.assertIn(original_control, serialized)
        self.assertEqual(len(created), 1, "reuse one mounted app within same root")

    def test_hierarchical_mode_is_reversible_and_preserves_original_options(self):
        from BertScript.jaal_original_mount import _jaal_layout_options
        original = {
            "height": "600px", "width": "100%",
            "interaction": {"hover": True},
            "physics": {"stabilization": {"iterations": 100}},
            "edges": {"arrows": {"to": True}, "width": 2},
            "nodes": {"font": {"size": 15}},
        }
        import copy
        snapshot = copy.deepcopy(original)
        tree = _jaal_layout_options(original, "hierarchical")
        self.assertTrue(tree["layout"]["hierarchical"]["enabled"])
        self.assertEqual(tree["layout"]["hierarchical"]["direction"], "UD")
        self.assertEqual(tree["layout"]["hierarchical"]["sortMethod"], "directed")
        self.assertFalse(tree["physics"]["enabled"])
        self.assertEqual(tree["edges"]["smooth"]["type"], "cubicBezier")
        self.assertEqual(tree["nodes"]["font"], original["nodes"]["font"])
        self.assertEqual(tree["nodes"]["shape"], "box")
        self.assertEqual(tree["nodes"]["widthConstraint"], {"maximum": 178})
        self.assertEqual(tree["nodes"]["margin"], 12)
        self.assertEqual(tree["layout"]["hierarchical"]["nodeSpacing"], 285)
        self.assertEqual(tree["layout"]["hierarchical"]["treeSpacing"], 370)
        self.assertEqual(tree["edges"]["arrows"], original["edges"]["arrows"])
        reset = _jaal_layout_options(original, "network")
        self.assertFalse(reset["layout"]["hierarchical"]["enabled"])
        self.assertTrue(reset["physics"]["enabled"])
        self.assertEqual(reset["physics"]["stabilization"],
                         snapshot["physics"]["stabilization"])
        self.assertEqual(reset["edges"]["smooth"]["type"], "dynamic")
        for field in ("height", "width", "interaction"):
            self.assertEqual(reset[field], snapshot[field])
        self.assertEqual(reset["nodes"]["font"], snapshot["nodes"]["font"])
        self.assertEqual(reset["nodes"]["shape"], "dot")
        self.assertFalse(reset["nodes"]["widthConstraint"])
        self.assertEqual(reset["nodes"]["margin"], 0)
        self.assertEqual(reset["edges"]["arrows"], snapshot["edges"]["arrows"])
        self.assertEqual(original, snapshot, "source settings must not be mutated")

        def merge_options(current, update):
            # Model vis-network setOptions()' recursive merge semantics.
            # An absent key is NOT cleared from the live network instance.
            result = copy.deepcopy(current)
            for key, value in update.items():
                if isinstance(value, dict) and isinstance(result.get(key), dict):
                    result[key] = merge_options(result[key], value)
                else:
                    result[key] = copy.deepcopy(value)
            return result

        effective_tree = merge_options(snapshot, tree)
        self.assertTrue(effective_tree["layout"]["hierarchical"]["enabled"])
        self.assertEqual(effective_tree["nodes"]["shape"], "box")
        self.assertEqual(effective_tree["nodes"]["widthConstraint"], {"maximum": 178})
        self.assertFalse(effective_tree["physics"]["enabled"])
        effective_network = merge_options(effective_tree, reset)
        self.assertFalse(effective_network["layout"]["hierarchical"]["enabled"])
        self.assertEqual(effective_network["nodes"]["shape"], "dot")
        self.assertFalse(effective_network["nodes"]["widthConstraint"])
        self.assertEqual(effective_network["nodes"]["margin"], 0)
        self.assertTrue(effective_network["physics"]["enabled"])
        self.assertEqual(effective_network["edges"]["smooth"]["type"], "dynamic")
        self.assertEqual(effective_network["edges"]["smooth"]["forceDirection"], "none")
        self.assertEqual(effective_network["edges"]["arrows"], snapshot["edges"]["arrows"])

        # LayoutEngine's exit-hierarchy backup can overwrite the stage-1
        # settings (physics to false and smooth to a bare boolean True).
        # That boolean changes only smooth.enabled in the vis.js parser,
        # leaving the tree's cubicBezier curve settings in place. Stage 2
        # must explicitly restore all affected options after the backup.
        after_engine_exit = copy.deepcopy(effective_network)
        after_engine_exit["physics"]["enabled"] = False
        after_engine_exit["edges"]["smooth"].update({
            "enabled": True, "type": "cubicBezier",
            "forceDirection": "vertical", "roundness": 0.28,
        })
        stage2 = {
            "physics": {"enabled": snapshot["physics"].get("enabled", True)},
            "edges": {"smooth": reset["edges"]["smooth"]},
            "nodes": {
                key: reset["nodes"][key]
                for key in ("shape", "widthConstraint", "margin", "borderWidth")
            },
        }
        final_state = merge_options(after_engine_exit, stage2)
        self.assertTrue(final_state["physics"]["enabled"])
        self.assertEqual(final_state["edges"]["smooth"]["type"], "dynamic")
        self.assertEqual(final_state["edges"]["smooth"]["forceDirection"], "none")
        self.assertEqual(final_state["edges"]["smooth"]["roundness"], 0.5)
        self.assertEqual(final_state["edges"]["arrows"], snapshot["edges"]["arrows"])
        self.assertEqual(final_state["nodes"]["shape"], "dot")
        self.assertFalse(final_state["nodes"]["widthConstraint"])
        # Respect an explicitly configured original width limit in network mode.
        custom = copy.deepcopy(original)
        custom["nodes"]["widthConstraint"] = {"maximum": 265}
        self.assertEqual(
            _jaal_layout_options(custom, "network")["nodes"]["widthConstraint"],
            {"maximum": 265},
        )
        self.assertEqual(custom["nodes"]["widthConstraint"], {"maximum": 265})
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            _jaal_layout_options(original, "invalid")

    def test_only_jaal_outer_rows_get_zero_gutters(self):
        from dash import html
        import dash_bootstrap_components as dbc
        from BertScript.jaal_original_mount import (
            _remove_embedded_jaal_outer_row_gutters,
        )
        nested = dbc.Row(html.Div("Preserved"), className="nested")
        logo = dbc.Row(html.Span("Logo"), className="column flex-display")
        graph = dbc.Row([dbc.Col(nested), dbc.Col(html.Div("Graph"))],
                        className="column flex-display")
        root = html.Div([logo, graph])
        _remove_embedded_jaal_outer_row_gutters(root)
        self.assertEqual(logo.className, "column flex-display g-0")
        self.assertEqual(graph.className, "column flex-display g-0")
        self.assertEqual(nested.className, "nested",
                         "nested Filter/Color layout must remain unchanged")
        _remove_embedded_jaal_outer_row_gutters(root)
        self.assertEqual(graph.className.count("g-0"), 1,
                         "normalizing twice must not stack CSS classes")
        with self.assertRaisesRegex(RuntimeError, "structure changed"):
            _remove_embedded_jaal_outer_row_gutters(html.Div([logo]))

    def test_iframe_fallback_is_bounded_when_javascript_is_disabled(self):
        from BertScript.jaal_original_panel import build_original_jaal_iframe
        frame = build_original_jaal_iframe("/jaal-original/test/")
        self.assertEqual(frame.src, "/jaal-original/test/")
        self.assertEqual(frame.className, "jaal-original-iframe")
        self.assertEqual(frame.style["height"], "800px")
        self.assertNotEqual(frame.style["height"], "1100px")
        self.assertEqual(frame.style["width"], "100%")
        self.assertEqual(frame.style["display"], "block")
        self.assertNotIn("overflow", frame.style)

    def test_sidebar_geometry_only_changes_visibility_and_bootstrap_width(self):
        from BertScript.jaal_original_mount import _sidebar_toggle_geometry
        expanded = _sidebar_toggle_geometry(0)
        collapsed = _sidebar_toggle_geometry(1)
        reopened = _sidebar_toggle_geometry(2)
        self.assertEqual(expanded[1], 9)
        self.assertEqual(collapsed[0]["display"], "none")
        self.assertEqual(collapsed[1], 12)
        self.assertEqual(reopened[0]["display"], "flex")
        self.assertEqual(expanded[0]["alignItems"], "flex-start")
        self.assertEqual(reopened[0]["alignItems"], "flex-start")
        self.assertEqual(reopened[1], 9)
        self.assertEqual(reopened, expanded)

    def test_logo_normalization_does_not_rewrite_other_images(self):
        from dash import html
        from BertScript.jaal_original_mount import _normalize_original_jaal_logo
        photo = html.Img(src="https://example.org/photo.png", width=800)
        newer_logo = html.Img(src="data:image/png;base64,AAAA", width=80)
        legacy_logo = html.Img(src="data:image/png;base64,BBBB", width="80px")
        tree = html.Div([photo, html.Div([newer_logo, legacy_logo])])
        self.assertTrue(_normalize_original_jaal_logo(tree))
        self.assertEqual(legacy_logo.width, 80)
        self.assertEqual(legacy_logo.style["width"], "80px")
        self.assertEqual(photo.width, 800)
        self.assertEqual(newer_logo.width, 80)
        self.assertFalse(_normalize_original_jaal_logo(tree))

    def test_lazy_build_error_keeps_browser_generic_but_logs_full_traceback(self):
        from flask import Flask
        from werkzeug.test import Client
        from werkzeug.wrappers import Response
        from BertScript.jaal_original_mount import OriginalJaalRouter

        def fails(_root, _prefix):
            raise AttributeError("missing_local_dependency_property")

        server = Flask(__name__)
        router = OriginalJaalRouter(build_app=fails)
        router.mount(server)
        with mock.patch(
            "BertScript.jaal_original_mount.subtree_stats",
            return_value={"root": "TW Affairs", "nodes": 77, "edges": 81},
        ):
            url, _ = router.prepare("TW Affairs")
        client = Client(server.wsgi_app, Response)
        with self.assertLogs(
            "BertScript.jaal_original_mount", level="ERROR"
        ) as logged:
            response = client.get(url)
        self.assertEqual(response.status_code, 503)
        body = response.get_data(as_text=True)
        self.assertIn("AttributeError", body)
        self.assertNotIn("missing_local_dependency_property", body)
        self.assertNotIn("Traceback", body)
        self.assertIn("missing_local_dependency_property",
                      "\n".join(logged.output))
        self.assertIn("Traceback", "\n".join(logged.output))
        self.assertEqual(router._apps, {})

    def test_ordinary_large_and_absolute_resource_limits(self):
        from BertScript.jaal_original_mount import OriginalJaalRouter
        router = OriginalJaalRouter(build_app=mock.Mock())
        with mock.patch("BertScript.jaal_original_mount.subtree_stats",
                        return_value={"root": "A", "nodes": 459, "edges": 534}):
            with self.assertRaisesRegex(ValueError, "勾選"):
                router.prepare("A")
            url, _ = router.prepare("A", confirmed_large=True)
            self.assertTrue(url.startswith("/jaal-original/"))
            self.assertEqual(router._apps, {}, "no expensive Jaal instance on prepare")
        with mock.patch("BertScript.jaal_original_mount.subtree_stats",
                        return_value={"root": "X", "nodes": 3001, "edges": 4000}):
            with self.assertRaisesRegex(ValueError, "安全上限"):
                router.prepare("X", confirmed_large=True)
        with mock.patch("BertScript.jaal_original_mount.subtree_stats",
                        return_value={"root": "X", "nodes": 2600, "edges": 5001}):
            with self.assertRaisesRegex(ValueError, "安全上限"):
                router.prepare("X", confirmed_large=True)

    def test_prepared_router_uses_fixed_roots_and_forwards_exact_sources(self):
        from flask import Flask
        from types import SimpleNamespace
        from werkzeug.test import Client
        from werkzeug.wrappers import Response
        from BertScript.jaal_original_mount import OriginalJaalRouter
        from ClassesTree.Visualization.embedded_tree import graph_from_edges

        child = Flask("prepared-child")
        child.add_url_rule("/", "root", lambda: "prepared")
        builder = mock.Mock(return_value=SimpleNamespace(server=child))
        router = OriginalJaalRouter(build_app=builder)
        graph = graph_from_edges([("New Root", "New Child")])
        files = ("/prepared/TopicTree.csv", "/prepared/TopicTree_AK4.csv")
        metadata = "/prepared/ClassTable.csv"
        router.configure_prepared(graph, files, metadata)
        parent = Flask("prepared-parent")
        router.mount(parent)
        with mock.patch("BertScript.jaal_original_mount.load_graph",
                        side_effect=AssertionError("default taxonomy read")):
            self.assertEqual(set(router.root_nodes()), {"New Root", "New Child"})
            url, stats = router.prepare("New Root")
            self.assertEqual(stats["nodes"], 2)
            builder.assert_not_called()
            self.assertEqual(Client(parent.wsgi_app, Response).get(url).status_code, 200)
        builder.assert_called_once_with("New Root", url, tree_files=files, class_path=metadata)
        with self.assertRaisesRegex(RuntimeError, "already fixed"):
            router.configure_prepared(graph, files, metadata)

    def test_real_taxonomy_preflight_counts_and_untrusted_roots(self):
        from BertScript.jaal_original_mount import subtree_stats
        tw = subtree_stats("TW Affairs")
        self.assertGreater(tw["nodes"], 20)
        self.assertLess(tw["nodes"], 250)
        self.assertGreater(tw["edges"], 20)
        self.assertGreater(subtree_stats("Spacetime Singularity Of Tree")["nodes"], 2000)
        with self.assertRaisesRegex(ValueError, "ClassLabel"):
            subtree_stats('TW Affairs"); __import__("os")')


class OriginalJaalSourceContractTests(unittest.TestCase):
    def test_preserves_standalone_jaal_and_both_stage4_panels(self):
        jaal = (ROOT / "ClassesTree" / "Visualization" / "jaal" / "jaalViewer.py"
                ).read_text(encoding="utf-8")
        entry = (ROOT / "BertScript" / "Test_result_Vis.py").read_text(
            encoding="utf-8")
        self.assertIn("JaalViewMain(", jaal)
        self.assertIn("Jaal(edge_df, node_df).plot(", jaal)
        self.assertIn("embedded_jaal = Jaal(edge_df, node_df)", jaal)
        self.assertIn("app = embedded_jaal.create(", jaal)
        self.assertIn(
            "return expose_embedded_jaal_text_color_choices(app, embedded_jaal.data)",
            jaal,
        )
        self.assertIn("node_df = prepare_embedded_jaal_nodes(node_df)", jaal)
        self.assertIn('embedded_jaal._callback_search_graph = search_full_classlabel', jaal)
        self.assertIn("enable_embedded_jaal_global_node_shapes(embedded_jaal)", jaal)
        # Jaal.create() cannot take host=; original .plot() can.
        create = jaal.split("if createMode == True:", 1)[1].split("else:", 1)[0]
        self.assertNotIn("host = hostIP", create)
        self.assertIn('str.contains(f"#T#{QueryRoot}#T#", regex=False', jaal)
        self.assertIn("build_tree_panel(),", entry)
        self.assertIn("build_original_jaal_panel(),", entry)
        self.assertIn("register_original_jaal(app)", entry)
        self.assertIn("jaal  # Original visdcc", (
            ROOT / "requirements.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
