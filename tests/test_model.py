import cobra

from gemloop.model import ModelView


def test_base_id_strips_compartment():
    assert ModelView.base_id("glu__L_c") == "glu__L"
    assert ModelView.base_id("h2o") == "h2o"


def test_carveme_style_compartments_resolve_to_short_suffix():
    m = cobra.Model("draft")
    m.compartments = {"C_c": "cytosol", "C_p": "periplasm", "C_e": "extracellular space"}
    m.add_metabolites([cobra.Metabolite("atp_c", compartment="C_c"), cobra.Metabolite("h_p", compartment="C_p")])
    view = ModelView(m)
    assert view.cytosol == "C_c"
    assert view.outer == "C_p"
    assert "atp" in view.metabolite_index("C_c")


def test_uptake_orientation(textbook):
    ex = textbook.reactions.EX_glc__D_e
    ModelView.set_max_uptake(ex, 5.0)
    assert ex.lower_bound == -5.0
    assert ModelView.uptake_flux(ex, -3.0) == 3.0


def test_objective_infeasible_is_zero(textbook):
    textbook.reactions.EX_glc__D_e.lower_bound = 0
    textbook.reactions.EX_o2_e.lower_bound = 0
    assert ModelView(textbook).objective() == 0.0
