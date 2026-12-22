"""A step's own variables, in the names its obs_data uses (step_variables.py)."""

import step_variables

VARIABLES = {
    "params": ["parameters/K_mod", "parameters/g_mod__i_Na", "parameters/R"],
    "odes": ["mod_module/q"],
    "algebraic": ["mod_module/S_eq", "mod__i_Na_module/i", "model/x"],
    "all_names": ["environment/time", "parameters/K_mod", "mod_module/S_eq"],
    "aliases": {"mod_module/K": "parameters/K_mod", "mod/K": "parameters/K_mod",
                "mod__i_Na_module/g": "parameters/g_mod__i_Na",
                "mod_module/R": "parameters/R", "mod_module/t": "environment/time"},
    "initial_values": {"mod_module/q": 1.0, "parameters/K_mod": 2.0},
    "units": {"parameters/K_mod": "mM"},
}


def test_an_instance_s_variables_take_its_name_in_the_target():
    assert step_variables.named_at(VARIABLES, "Frog") == {
        "params": ["Frog/K", "Frog__i_Na/g", "parameters/R"],
        "odes": ["Frog/q"],
        # a component that only starts like the instance's is another one
        "algebraic": ["Frog/S_eq", "Frog__i_Na/i", "model/x"],
        "all_names": ["environment/time", "Frog/K", "Frog/S_eq"],
        "aliases": {"Frog/R": "parameters/R", "Frog/t": "environment/time"},
        "initial_values": {"Frog/q": 1.0, "Frog/K": 2.0},
        "units": {"Frog/K": "mM"},
    }


def test_a_submodule_s_instance_keeps_its_whole_path():
    named = step_variables.named_at(VARIABLES, "cell__soma")
    assert named["algebraic"][:2] == ["cell__soma/S_eq", "cell__soma__i_Na/i"]
