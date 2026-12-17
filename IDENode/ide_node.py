import os
from pathlib import Path
import types
from server import PromptServer
from aiohttp import web
import time
import json
import logging
import re
from functools import wraps
import shutil
import tempfile

from .ide_paths import (
    IdePathError,
    available_languages,
    resolve_code_path,
    validate_filename,
    validate_language,
)

# Directory node
DIR_IDENODE = Path(__file__)

# Directory with codes
DIR_IDENODE_CODES = DIR_IDENODE.parents[1] / "web_alekpet_nodes" / "lib" / "idenode" / "codes"

# Resolved codes directory, every file path from a request is checked against it
CODES_ROOT = DIR_IDENODE_CODES.resolve()

remove_type_name = re.compile(r"(\{.*\})", re.I | re.M)

# Hack: string type that is always equal in not equal comparisons, thanks pythongosssss
class AnyType(str):
    def __ne__(self, __value: object) -> bool:
        return False


PY_CODE = AnyType("*")
IDEs_DICT = {}


def getFilesInDir(folder, ext="*.json"):
    if not folder.exists():
        raise ValueError(f"[IDENode] Not found directory '{folder}'!")

    list_files = [
        item.name
        for item in folder.rglob(ext)
        if item.is_file() and not item.is_symlink()
    ]
    return list_files


# Get all codes
@PromptServer.instance.routes.get("/alekpet/ide_node_get_codes")
async def get_codes_files(request):
    try:
        codes = []

        for language in available_languages(CODES_ROOT):
            for code_file in (CODES_ROOT / language).glob("*.json"):
                if not code_file.is_file() or code_file.is_symlink():
                    continue

                try:
                    code_data = code_file.read_text(encoding="utf-8", errors="replace")
                    file_stat = code_file.stat()
                except OSError:
                    continue

                codes.append(
                    {
                        "filename": code_file.name,
                        "code": code_data,
                        "language": language,
                        "size": file_stat.st_size,
                    }
                )

        codes.sort(key=lambda item: item["filename"], reverse=True)
        return web.json_response({"success": True, "codes": codes})
    except IdePathError as e:
        return web.json_response({"success": False, "error": str(e)}, status=e.status)
    except OSError:
        logging.exception("[IDENode] Failed to list the codes directory")
        return web.json_response(
            {"success": False, "error": "Failed to read the codes directory!"},
            status=500,
        )


# Check javascript complete
@PromptServer.instance.routes.post("/alekpet/ide_node_check_js_complete")
async def check_js_complete(request):
    json_data = await request.json()
    unique_id = json_data.get("unique_id", None)
    result_code = json_data.get("result_code", None)

    if (
        unique_id is not None
        and unique_id in IDEs_DICT
        and result_code
        and result_code is not None
    ):
        IDEs_DICT[unique_id].js_result = result_code
        IDEs_DICT[unique_id].js_complete = True
        return web.json_response({"status": "Ok", "message": "The JavaScript code is completed!"},
        status=200)

    return web.json_response({"status": "Error", "message": "The JavaScript code will be executed..."},
        status=200)


# ------------ START -> CODE MANAGER ------------
def ide_error(message, status=400):
    return web.json_response({"status": "error", "message": message}, status=status)


def validate_ide_params(extra_filenames=()):
    """Validate the language (and file names) supplied by the HTTP client.

    The code manager endpoints are reachable without authentication, so the
    values used to build filesystem paths are validated once here and the
    canonical values are stored on the request for the handler to use.
    """

    def decorator(func):
        @wraps(func)
        async def wrapper(request, *args, **kwargs):
            try:
                data = {}

                if request.method == "POST" and request.can_read_body:
                    try:
                        payload = await request.json()
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        return ide_error("Invalid JSON body!")

                    if not isinstance(payload, dict):
                        return ide_error("Invalid JSON body!")

                    data = payload

                language = validate_language(
                    request.match_info.get("language") or data.get("language") or "python",
                    CODES_ROOT,
                )
                filename = validate_filename(
                    request.match_info.get("filename") or data.get("filename")
                )

                validated = {
                    "language": language,
                    "filename": filename,
                    "data": data,
                }

                for key in extra_filenames:
                    validated[key] = validate_filename(data.get(key))

                request["ide"] = validated
                return await func(request)

            except IdePathError as error:
                return ide_error(str(error), error.status)
            except Exception:
                logging.exception("[IDENode] Failed to handle %s", request.path)
                return ide_error("Internal error!", status=500)

        return wrapper

    return decorator


# Load codes
@PromptServer.instance.routes.get("/alekpet/ide_node_load_codes/{language}")
async def load_codes(request):
    requested_language = request.match_info.get("language") or "python"

    try:
        language = validate_language(requested_language, CODES_ROOT)
        list_codes = getFilesInDir(CODES_ROOT / language)
    except IdePathError as e:
        return web.json_response(
            {
                "status": "error",
                "message": str(e),
                "codes": [],
                "language": requested_language,
            },
            status=e.status,
        )
    except (OSError, ValueError):
        logging.exception("[IDENode] Failed to list the codes directory")
        return web.json_response(
            {
                "status": "error",
                "message": "Failed to read the codes directory!",
                "codes": [],
                "language": requested_language,
            },
            status=500,
        )

    return web.json_response({"status": "Ok", "codes": list_codes, "language": language}, status=200)


# Save code in file
@PromptServer.instance.routes.post("/alekpet/ide_node_save_code")
@validate_ide_params()
async def save_code(request):
    ide = request["ide"]
    language = ide["language"]
    data = ide["data"]

    save_path = resolve_code_path(language, ide["filename"], CODES_ROOT, add_json_suffix=True)

    json_data = {
        "language": language,
        "inputs": data.get("inputs", []),
        "outputs": data.get("outputs", []),
        "code": data.get("code", ""),
    }

    try:
        with open(save_path, "w", encoding="utf-8", errors="replace") as file:
            json.dump(json_data, file, ensure_ascii=False, indent=2)

        list_codes = getFilesInDir(CODES_ROOT / language)
    except OSError:
        logging.exception("[IDENode] Failed to save the code file '%s'", save_path.name)
        return ide_error("Failed to save the code file!", status=500)

    return web.json_response(
        {
            "status": "Ok",
            "codes": list_codes,
            "language": language,
            "message": f"Code from '{language}' save to '{save_path.name}' successfully!",
        },
        status=200,
    )


# Remove file code
@PromptServer.instance.routes.post("/alekpet/ide_node_remove_code")
@validate_ide_params()
async def remove_code(request):
    ide = request["ide"]
    language = ide["language"]
    filename = ide["filename"]

    path_file_name = resolve_code_path(language, filename, CODES_ROOT)

    try:
        if not path_file_name.is_file():
            return ide_error(f"Filename '{filename}' not exists!", status=400)

        path_file_name.unlink(missing_ok=True)
        list_codes = getFilesInDir(CODES_ROOT / language)
    except OSError:
        logging.exception("[IDENode] Failed to remove the code file '%s'", filename)
        return ide_error("Failed to remove the code file!", status=500)

    return web.json_response(
        {
            "status": "Ok",
            "codes": list_codes,
            "message": f"Filename '{filename}' deleted successfully!",
        },
        status=200,
    )


# Rename file code
@PromptServer.instance.routes.post("/alekpet/ide_node_rename_code")
@validate_ide_params(extra_filenames=("old_filename",))
async def rename_code(request):
    ide = request["ide"]
    language = ide["language"]
    old_filename = ide["old_filename"]
    filename = ide["filename"]

    old_path = resolve_code_path(language, old_filename, CODES_ROOT)
    new_path = resolve_code_path(language, filename, CODES_ROOT, add_json_suffix=True)

    try:
        if not old_path.is_file():
            return ide_error(f"Filename '{old_filename}' not exists!", status=400)

        old_path.rename(new_path)
        list_codes = getFilesInDir(CODES_ROOT / language)
    except OSError:
        logging.exception(
            "[IDENode] Failed to rename the code file '%s'", old_filename
        )
        return ide_error("Failed to rename the code file!", status=500)

    return web.json_response(
        {
            "status": "Ok",
            "codes": list_codes,
            "message": f"Filename '{old_filename}' has renamed to '{filename}' successfully!",
        },
        status=200,
    )


# ------------ END -> CODE MANAGER ------------


def wait_js_complete(unique_id, time_out=40, poll_interval=0.2):
    start_time = time.time()

    while time.time() - start_time < time_out:
        node = IDEs_DICT.get(unique_id)

        if node is None:
            return False

        if getattr(node, "js_complete", False) and node.js_result is not None:
            node.js_complete = False
            return True

        time.sleep(poll_interval)

    IDEs_DICT.pop(unique_id, None)

    return False


# - Thank you very much for the class -> Trung0246 -
# - https://github.com/Trung0246/ComfyUI-0246/blob/main/utils.py#L51
class TautologyStr(str):
	def __ne__(self, other):
		return False


class ByPassTypeTuple(tuple):
	def __getitem__(self, index):
		if index > 0:
			index = 0
		item = super().__getitem__(index)
		if isinstance(item, str):
			return TautologyStr(item)
		return item
# ---------------------------


class IDENode:
    def __init__(self):
        self.js_complete = False
        self.js_result = None

    @classmethod
    def INPUT_TYPES(s):

        return {
            "optional": {},
            "required": {
                "language": (
                    (["python", "javascript"]),
                    {"default": "python"},
                ),
                "pycode": (
                    "PYCODE",
                    {
                        "default": """# !!! Attention, do not insert unverified code !!!
# ---- Example code ----
# Globals inputs variables: var1, var2, var3, user variables ...
from time import strftime
def runCode():
    nowDataTime = strftime("%Y-%m-%d %H:%M:%S")
    return f"Hello ComfyUI with us today {nowDataTime}!"
result = runCode()"""
                    },
                ),
            },
            "hidden": {"unique_id": "UNIQUE_ID", "extra_pnginfo": "EXTRA_PNGINFO", "prompt": "PROMPT", "update_node": ("INT", {"default": 0, "hidden": True})},
        }

    RETURN_TYPES = ByPassTypeTuple((PY_CODE,))
    RETURN_NAMES =  ("result",)
    FUNCTION = "exec_py"
    DESCRIPTION = "IDE Node is an node that allows you to run code written in Python or Javascript directly in the node."
    CATEGORY = "AlekPet Nodes/experiments"

    def exec_py(self, **kwargs):
        pycode = kwargs.get("pycode")
        language = kwargs.get("language")
        unique_id = kwargs.get("unique_id")
        prompt = kwargs.get("prompt")
        extra_pnginfo = kwargs.get("extra_pnginfo")

        # Set global IDEs_DICT unique_id this instance
        IDEs_DICT.setdefault(unique_id, self)

        # Inputs and outputs vars
        outputs = {}
        input_valid = {}

        workflow = extra_pnginfo.get("workflow") if extra_pnginfo else None
        if workflow:
            reserved_inputs_keys = {
                "Load code",
                "pycode",
                "language"
            }

            # Get inputs vars from prompt (widgets values)
            prompt_node  = prompt.get(str(unique_id)) if prompt else None
            if prompt_node:
                prompt_dict = prompt_node["inputs"]

                input_valid = {
                    prop: prompt_dict[prop]
                    for prop in prompt_dict
                    if prop not in reserved_inputs_keys
                }

            # Get outputs vars
            for node in workflow['nodes']:
                if str(node['id']) == str(unique_id):
                    outputs_valid = [
                        output
                        for output in node.get('outputs', [])
                        if output.get('name','') != ''
                        and output.get('type','') != ''
                    ]

                    outputs = {
                        output['name']: None
                        for output in outputs_valid
                    }

                    self.RETURN_TYPES = ByPassTypeTuple(output["type"] for output in outputs_valid)
                    self.RETURN_NAMES = tuple(name for name in outputs.keys())
                    break

        my_namespace = types.SimpleNamespace()
        my_namespace.__dict__.update(outputs)

        if input_valid:
            my_namespace.__dict__.update(input_valid)


        reserved_keys = {
            "extra_pnginfo",
            "unique_id",
            "pycode",
            "language",
            "prompt",
        }

        my_namespace.__dict__.update({prop: kwargs[prop] for prop in kwargs if prop not in reserved_keys})
        my_namespace.__dict__.setdefault("result", "The result variable is not assigned")

        # Run Python code
        if language == "python":
            try:
                exec(pycode, my_namespace.__dict__)
            except Exception as e:
                my_namespace.result = f"Error in python code: {e}"
                PromptServer.instance.send_sync(
                "alekpet_py_result",
                {
                    "unique_id": unique_id,
                    "error": my_namespace.result,
                },
            )

            exclude_keys = {
                "__builtins__",
                *kwargs.keys(),
                *input_valid.keys(),
            }

            new_dict = {key: value for key, value in my_namespace.__dict__.items() if key not in exclude_keys and not callable(value)}

            return tuple(new_dict.values())

        else:
            # Run Javascript code
            node = IDEs_DICT.get(unique_id)

            if node is None:
                return (f"IDENode_{unique_id}: JS node not found",)

            node.js_complete = False
            node.js_result = None

            new_dict = {key: value for key, value in my_namespace.__dict__.items() if key != '__builtins__' and not callable(value)}

            # Dumps json
            try:
                vars_json = json.dumps(new_dict)
            except TypeError as e:
                return (f"IDENode_{unique_id}: JSON serialization error: {e}",)

            PromptServer.instance.send_sync(
                "alekpet_js_result",
                {
                    "unique_id": unique_id,
                    "vars": vars_json
                },
            )

            if not wait_js_complete(unique_id):
                error = f"IDENode_{unique_id}: JavaScript execution timed out"
                print(error)
                my_namespace.result = error
                return tuple(my_namespace.result)


            node = IDEs_DICT.get(unique_id)
            if node is None or node.js_result is None:
                return (f"IDENode_{unique_id}: JavaScript result missing",)

            print(f"IDENode_{unique_id}: Data received successful!")

            return tuple(node.js_result)