import os
import yaml
import json
import numpy as np

from lynguine import access

import warnings

from lynguine.util.misc import to_valid_var, extract_full_filename, remove_nan
import lynguine

from lynguine.config.context import Context
from lynguine.log import Logger

from referia.config.dialect import (
    effective_config_version,
    enforce_config_version,
    normalise_referia_config,
)
from referia.config.inherit_view import (
    PARENT_ASSESSOR_LINK_KEY,
    collect_interface_layers,
)


ctxt = Context()
log = Logger(
    name=__name__,
    level=ctxt._data["logging"]["level"],
    filename=ctxt._data["logging"]["filename"],
)


GSPREAD_AVAILABLE=True
try:
    import gspread_pandas.conf as gspdconf
except ImportError:
    GSPREAD_AVAILABILE=False


def nodes(user_file="_referia.yml", directory="."):
    filename = os.path.join(os.path.expandvars(directory), user_file)
    if not os.path.exists(filename):
        return []
    
    from referia.config.files import read_config_mapping

    conf = read_config_mapping(filename)

    if "title" in conf:
        key = to_valid_var(conf["title"])
    else:
        key = to_valid_var(directory)

    chain = [(key, directory)]
    if "inherit" in conf:
        chain += nodes(user_file=user_file, directory=conf["inherit"]["directory"]) 
    return chain

    
class Interface(lynguine.config.interface.Interface):
    @classmethod
    def default_config_file(cls):
        """
        Return the default configuration file name
        """
        return "_referia.yml"

    @classmethod
    def from_file(cls, user_file=None, directory=".", **kwargs):
        """Load ``_referia.md`` when the default yml name is missing."""
        from referia.config.files import REFERIA_CONFIG_FILENAMES, config_filename

        if user_file is None:
            user_file = config_filename(directory)
        elif isinstance(user_file, str):
            path = os.path.join(os.path.expandvars(directory), user_file)
            if (
                not os.path.exists(path)
                and user_file in REFERIA_CONFIG_FILENAMES
            ):
                user_file = config_filename(directory)
        return super().from_file(user_file=user_file, directory=directory, **kwargs)

    @classmethod
    def _read_yaml_or_empty(cls, fname, field, raise_error_if_not_found):
        """Read YAML or markdown-frontmatter configs."""
        from referia.config.files import read_config_mapping

        if os.path.exists(fname):
            try:
                data = read_config_mapping(fname)
            except yaml.YAMLError as exc:
                errmsg = f'Error reading yaml file "{fname}", error: {exc}'
                log.error(errmsg)
                raise ValueError(errmsg) from exc
            if field is not None:
                if field in data:
                    data = data[field]
                else:
                    raise ValueError(
                        f'Field "{field}" specified but not found in file "{fname}"'
                    )
            if data == {} and raise_error_if_not_found:
                errmsg = f'No data found in "{fname}".'
                log.error(errmsg)
                raise ValueError(errmsg)
            return data
        return super()._read_yaml_or_empty(
            fname, field, raise_error_if_not_found
        )
    
    def __init__(
        self,
        data=None,
        directory=None,
        user_file=None,
        allowed_roots=None,
        unbounded_paths=False,
        cwd_sandbox=False,
        allow_unversioned=False,
        version_enforcement=None,
        **kwargs,
    ):
        """
        Initialise the interface object. The referia interface is converted to a linguine interface.

        :param data: The data to be loaded in.
        :type data: dict
        :param allowed_roots: Forwarded to lynguine ``Interface`` (path jail).
        :param unbounded_paths: Forwarded to lynguine ``Interface``.
        :param cwd_sandbox: Forwarded to lynguine ``Interface`` when supported.
        :param allow_unversioned: Skip missing ``referia_config_version`` checks.
        :param version_enforcement: ``off`` / ``warn`` / ``error``; default from
            ``REFERIA_CONFIG_VERSION_ENFORCEMENT`` (currently warn).
        :return: None
        """
        import inspect

        self.directory = directory
        self.user_file = user_file

        if data is None:
            data = {}

        # Capture dialect generation before normalise rewrites v1 keys.
        self._referia_dialect_version = effective_config_version(data)

        # CIP-000F: version field policy, then dialect normalise
        enforce_config_version(
            data,
            directory=directory,
            user_file=user_file,
            mode=version_enforcement,
            allow_unversioned=allow_unversioned,
        )

        log.debug("Normalising referia config dialect to lynguine form.")
        normalise_referia_config(
            data, directory=directory, user_file=user_file
        )

        # Referia-only label; do not pass through as a lynguine data key.
        self._referia_config_version = data.pop("referia_config_version", None)

        # Load templates if present (CIP-0006: Template Expansion)
        self._templates = {}
        if "templates" in data:
            log.debug("Loading templates from configuration")
            self._load_templates(data["templates"], directory)

        # Expand templates in review section if present
        if "review" in data and self._templates:
            log.debug("Expanding templates in review section")
            data["review"] = self._expand_templates_in_review(data["review"])

        # Store expanded config for inspection (useful for testing)
        self._config = data

        # create suffices for timestamp columns
        if "modified_suffix" not in data:
            data["modified_suffix"] = "modified"

        if "created_suffix" not in data:
            data["created_suffix"] = "created"

        if "review" in data:
            data["review"] = self._expand_review_cluster(data["review"])

        # Extract all fields from the review interface
        review_columns = self._extract_review_write_fields(data)
        modified_columns = {}
        created_columns = {}

        for column in review_columns.copy():
            modified_columns[column] = column + "_" + data["modified_suffix"]
            created_columns[column] = column + "_" + data["created_suffix"]

        output_types = ["output", "series"]
        for output_type in output_types:
            if output_type in data:
                if "columns" not in data[output_type] and review_columns:
                    log.debug(
                        f"No columns specified in {output_type}, "
                        "auto-generating from review fields"
                    )
                    data[output_type]["columns"] = review_columns.copy()

                if "columns" in data[output_type]:
                    for column in data[output_type]["columns"]:
                        if column in modified_columns:
                            if (
                                modified_columns[column]
                                not in data[output_type]["columns"]
                            ):
                                data[output_type]["columns"].append(
                                    modified_columns[column]
                                )
                                log.debug(
                                    f'Adding column as "{modified_columns[column]}" '
                                    f'to "{output_type}" outputs.'
                                )
                        if column in created_columns:
                            if (
                                created_columns[column]
                                not in data[output_type]["columns"]
                            ):
                                data[output_type]["columns"].append(
                                    created_columns[column]
                                )
                                log.debug(
                                    f'Adding column as "{created_columns[column]}" '
                                    f'to "{output_type}" outputs.'
                                )

        log.debug(
            'End conversion of "referia" form into "linguine" standard form.'
        )

        # Forward path-jail kwargs expected by lynguine Interface.from_file.
        # Older lynguine builds only accept data/directory/user_file.
        parent_params = inspect.signature(super().__init__).parameters
        parent_kwargs = {
            "data": data,
            "directory": directory,
            "user_file": user_file,
        }
        if "allowed_roots" in parent_params and allowed_roots is not None:
            parent_kwargs["allowed_roots"] = allowed_roots
        if "unbounded_paths" in parent_params:
            parent_kwargs["unbounded_paths"] = unbounded_paths
        if "cwd_sandbox" in parent_params:
            parent_kwargs["cwd_sandbox"] = cwd_sandbox
        for key, value in kwargs.items():
            if key in parent_params:
                parent_kwargs[key] = value

        # Snapshot this node's own viewer/review before lynguine inherit
        # deletes ignored keys from *parent* ``_data`` (CIP-0018).
        viewer = data.get("viewer")
        if viewer is None:
            self._layer_viewer = []
        elif isinstance(viewer, list):
            self._layer_viewer = list(viewer)
        else:
            self._layer_viewer = [viewer]
        review = data.get("review")
        if review is None:
            self._layer_review = []
        elif isinstance(review, list):
            self._layer_review = list(review)
        else:
            self._layer_review = [review]
        self._layer_title = data.get("title")

        super().__init__(**parent_kwargs)

    def _load_templates(self, templates_config, directory):
        """
        Load template definitions from inline or external sources.
        
        Part of CIP-0006: Template Expansion System
        
        :param templates_config: Dictionary of template definitions
        :type templates_config: dict
        :param directory: Base directory for resolving template file paths
        :type directory: str
        :return: None (templates stored in self._templates)
        """
        for template_name, template_def in templates_config.items():
            log.debug(f"Loading template: {template_name}")
            
            if 'file' in template_def:
                # External template - load from file
                template_path = template_def['file']
                if not os.path.isabs(template_path):
                    # Resolve relative path from config directory
                    template_path = os.path.join(directory, template_path)
                template_path = os.path.expandvars(template_path)
                
                if not os.path.exists(template_path):
                    raise ValueError(
                        f"Template file for '{template_name}' not found: {template_path}"
                    )
                
                try:
                    with open(template_path, 'r') as f:
                        template_content = yaml.load(f, Loader=yaml.FullLoader)
                except yaml.YAMLError as e:
                    raise ValueError(
                        f"Error parsing YAML in template file '{template_path}': {e}"
                    )
                
                self._templates[template_name] = template_content
                
            else:
                # Inline template - use as-is
                self._templates[template_name] = template_def
            
            # Validate template structure
            if 'pattern' not in self._templates[template_name]:
                raise ValueError(
                    f"Template '{template_name}' must have a 'pattern' key. "
                    f"Found keys: {list(self._templates[template_name].keys())}"
                )
            
            pattern = self._templates[template_name]['pattern']
            if not isinstance(pattern, list):
                raise ValueError(
                    f"Template '{template_name}' pattern must be a list, "
                    f"got {type(pattern).__name__}"
                )
            
            log.debug(f"Successfully loaded template '{template_name}' with {len(pattern)} elements")
    
    def _expand_templates_in_review(self, review, depth=0, max_depth=10, expansion_chain=None):
        """
        Recursively expand template references in review section.
        
        Part of CIP-0006: Template Expansion System
        Supports nested templates where a template's pattern can reference other templates.
        
        :param review: Review configuration (may contain template references)
        :type review: list
        :param depth: Current recursion depth (for preventing infinite loops)
        :type depth: int
        :param max_depth: Maximum allowed nesting depth
        :type max_depth: int
        :param expansion_chain: Stack of template names currently being expanded (for circular detection)
        :type expansion_chain: list or None
        :return: Expanded review configuration
        :rtype: list
        """
        if expansion_chain is None:
            expansion_chain = []
        
        if depth > max_depth:
            chain_str = " -> ".join(expansion_chain)
            raise ValueError(
                f"Maximum template nesting depth ({max_depth}) exceeded. "
                f"Expansion chain: {chain_str}"
            )
        
        expanded_review = []
        
        for entry in review:
            if isinstance(entry, dict) and 'template' in entry:
                # This is a template reference - expand it
                template_name = entry['template']
                instances = entry.get('instances', [])
                
                if template_name not in self._templates:
                    raise ValueError(
                        f"Template '{template_name}' referenced but not defined. "
                        f"Available templates: {list(self._templates.keys())}"
                    )
                
                # Check for circular reference
                if template_name in expansion_chain:
                    chain_str = " -> ".join(expansion_chain + [template_name])
                    raise ValueError(
                        f"Circular template reference detected: {chain_str}"
                    )
                
                # Check if template instance has visible_if condition
                template_visible_if = entry.get('visible_if')
                
                # Expand each instance
                for instance in instances:
                    expanded_entries = self._expand_template_instance(
                        template_name,
                        instance
                    )
                    
                    # If template instance has visible_if, apply it to all expanded widgets
                    if template_visible_if is not None:
                        for expanded_entry in expanded_entries:
                            if isinstance(expanded_entry, dict):
                                # Add visible_if to each widget (unless it already has one)
                                if 'visible_if' not in expanded_entry:
                                    expanded_entry['visible_if'] = template_visible_if
                    
                    # Recursively expand any nested template references
                    nested_expanded = self._expand_templates_in_review(
                        expanded_entries,
                        depth=depth + 1,
                        max_depth=max_depth,
                        expansion_chain=expansion_chain + [template_name]
                    )
                    expanded_review.extend(nested_expanded)
            else:
                # Not a template reference - keep as-is
                expanded_review.append(entry)
        
        return expanded_review
    
    def _expand_template_instance(self, template_name, instance_params):
        """
        Expand a single template instance with parameter substitution.
        
        Part of CIP-0006: Template Expansion System
        
        :param template_name: Name of template to expand
        :type template_name: str
        :param instance_params: Parameters for this instance
        :type instance_params: dict
        :return: List of expanded entries
        :rtype: list
        """
        template = self._templates[template_name]
        pattern = template['pattern']
        
        # Deep copy pattern and substitute parameters
        expanded_pattern = self._substitute_parameters(pattern, instance_params, template_name)
        
        return expanded_pattern
    
    def _substitute_parameters(self, obj, params, template_name=None):
        """
        Recursively substitute parameters in an object structure.
        
        Part of CIP-0006: Template Expansion System
        
        Replaces {param_name} placeholders with values from params dict.
        
        :param obj: Object to substitute in (dict, list, str, or other)
        :type obj: any
        :param params: Parameter values
        :type params: dict
        :param template_name: Template name (for error messages)
        :type template_name: str
        :return: Object with parameters substituted
        :rtype: same type as obj
        """
        import re
        import copy
        
        if isinstance(obj, str):
            # Find all %param% placeholders for template parameters
            # This syntax is distinct from {{liquid}} and {display} to avoid confusion
            # Note: The regex won't match %% (escaped percent), only %word%
            placeholders = re.findall(r'%(\w+)%', obj)
            
            # Check for missing parameters
            for placeholder in placeholders:
                if placeholder not in params:
                    template_info = f" in template '{template_name}'" if template_name else ""
                    raise ValueError(
                        f"Parameter '%{placeholder}%' is required{template_info} "
                        f"but not provided in instance. "
                        f"Available parameters: {list(params.keys())}"
                    )
            
            # Substitute all parameters
            result = obj
            for param_name, param_value in params.items():
                placeholder = f"%{param_name}%"
                # Convert to string if needed
                param_str = str(param_value) if not isinstance(param_value, str) else param_value
                result = result.replace(placeholder, param_str)
            
            # After substitution, unescape %% to % (following Windows batch convention)
            # This allows literal % signs to be included as %%
            result = result.replace('%%', '%')
            
            return result
        
        elif isinstance(obj, dict):
            # Recursively substitute in dictionary
            result = {}
            for key, value in obj.items():
                # Substitute in both key and value
                new_key = self._substitute_parameters(key, params, template_name)
                new_value = self._substitute_parameters(value, params, template_name)
                result[new_key] = new_value
            return result
        
        elif isinstance(obj, list):
            # Recursively substitute in list
            return [
                self._substitute_parameters(item, params, template_name)
                for item in obj
            ]
        
        else:
            # Other types (int, bool, None, etc.) - return as-is
            return obj
        
    @classmethod
    def _expand_review_cluster(cls, review):
        """
        Expand the review section of the interface into a linguine form.

        :param review: The review section of the interface.
        :type review: dict
        :return: The expanded review section.
        :rtype: dict
        """
        expanded_review = []
        for entry in review:
            cluster = {}
            if "type" in entry:
                if entry["type"] == "group":
                    
                    #raise ValueError("Got here")
                    cluster["type"] = "group"
                    cluster["entries"] = expand_group_review(entry)
                elif entry["type"] == "Section":
                    # Collapsible widget group: title + nested entries/children.
                    cluster["type"] = "Section"
                    if "title" in entry:
                        cluster["title"] = entry["title"]
                    elif "liquid" in entry:
                        cluster["title"] = entry["liquid"]
                    if "entries" in entry:
                        cluster["entries"] = entry["entries"]
                    elif "children" in entry:
                        cluster["entries"] = expand_group_review(entry)
                    else:
                        cluster["entries"] = []
                    # Preserve chrome flags (open, collapse) — otherwise
                    # listing cache buttons cannot stay outside <details>.
                    args = dict(entry.get("args") or {})
                    for key in ("open", "collapse", "collapsible"):
                        if key in entry and key not in args:
                            args[key] = entry[key]
                    if args:
                        cluster["args"] = args
                elif entry["type"] in [
                        "Criterion",
                        "CriterionComment",
                        "CriterionCommentDate",
                        "CriterionCommentRedAmberGreen",
                        "CriterionCommentRaisesMeetsLowers",
                        "CriterionCommentRaisesMeetsLowersFlag",
                        "CriterionCommentScore"
                ]:
                    cluster["type"] = "composite"
                    cluster["entries"] = expand_composite_review(entry)                    
                elif entry["type"] == "load":
                    cluster["type"] = "load"
                    cluster["filename"] = extract_full_filename(entry["details"])
                    cluster["entries"] = expand_load_review(entry)
                elif entry["type"] == "loop":
                    cluster["type"] = "loop"
                    if "start" in entry:
                        cluster["start"] = entry["start"]
                    else:
                        raise ValueError("Missing start entry in loop")                        
                    if "stop" in entry:
                        cluster["stop"] = entry["stop"]
                    else:
                        raise ValueError("Missing stop entry in loop")
                    if "step" in entry:
                        cluster["step"] = entry["step"]
                    tmp = entry.copy()
                    body = tmp["body"]
                    if not isinstance(body, list):
                        body = [body]
                    tmp["children"] = body
                    del tmp["body"]
                    cluster["entries"] = expand_group_review(tmp) # expand loop review only used when start and stop known at run-time.                        
                else:
                    cluster = entry
            # Call recursively to expand the review section.      
            if "entries" in cluster:
                cluster["entries"] = cls._expand_review_cluster(cluster["entries"])
            expanded_review.append(cluster)
            
        return expanded_review

    def _process_parent(self) -> None:
        """
        Process the parent interface.

        :return: None
        """
        
        default_append = ["viewer"]
        default_ignore = ["compute", "review", "execute"]
        inherit = self._data["inherit"]

        if "append" not in inherit:
            inherit["append"] = list(default_append)

        if "ignore" not in inherit:
            inherit["ignore"] = list(default_ignore)

        for ignore in default_ignore:
            if ignore not in inherit["ignore"]:
                inherit["ignore"].append(ignore)

        for append in default_append:
            if append not in inherit["ignore"] and append not in inherit["append"]:
                inherit["append"].append(append)

        reuse = inherit.get("reuse") or []
        if isinstance(reuse, str):
            reuse = [reuse]
        for key in reuse:
            if key == "execute":
                continue
            while key in inherit["ignore"]:
                inherit["ignore"].remove(key)

        # CIP-002D: ``execute`` is never inherited, even via ``reuse`` or ``append``.
        if "execute" not in inherit["ignore"]:
            inherit["ignore"].append("execute")
        while "execute" in inherit["append"]:
            inherit["append"].remove("execute")

        # Add links to parent assessment by placing in viewer, unless the
        # child owns chrome (`inherit.ignore` includes `viewer`; CIP-001C).
        if "viewer" not in inherit["ignore"]:
            viewelem = {
                "display": (
                    'Parent assesser available <a href="'
                    + os.path.relpath(
                        os.path.expandvars(self._parent._directory),
                        self._directory,
                    )
                    + '" target="_blank">here</a>.'
                ),
                PARENT_ASSESSOR_LINK_KEY: True,
            }
            if "viewer" in self._data:
                if type(self._data["viewer"]) is list:
                    self._data["viewer"] = [viewelem] + self._data["viewer"]
                else:
                    self._data["viewer"] = [viewelem, self._data["viewer"]]
            else:
                self._data["viewer"] = [viewelem]

        super()._process_parent()

    def interface_layers(self):
        """Root-first inherit layers from each node's own ``_data``.

        Returns a list of :class:`~referia.config.inherit_view.InterfaceLayer`
        (title, directory, viewer, review, writable, is_self).  Does not use
        lynguine ``__getitem__`` for ``viewer`` / ``review`` (those lists are
        already merged and drop provenance). CIP-0018.
        """
        return collect_interface_layers(self)

    def execute_fields(self) -> list[str]:
        """Return this stage's own ``execute`` PopulateButton field names (CIP-002D).

        Reads only ``self._data`` so ``execute`` is never inherited from an
        ancestor interface. Returns ``[]`` when ``execute`` is omitted.
        """
        if "execute" not in self._data:
            return []
        raw = self._data["execute"]
        if not isinstance(raw, list):
            raise ValueError(
                f"'execute' must be a list of PopulateButton field names, "
                f"got {type(raw).__name__}"
            )
        out: list[str] = []
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(
                    f"'execute' entries must be non-empty strings, got {item!r}"
                )
            out.append(item.strip())
        return out

            
def expand_load_review(details):
    """
    Extract details from a separate file where they're specified.

    :param details: The details of the scoring element.
    :type details: dict
    """
    # This is a link to a widget specification stored in a file
    if "details" not in details:
        raise ValueError("Load reviewer needs to provide load details as entry under \"details\"")
    df,  newdetails = access.io.read_data(details["details"])
    return_details = []
    for ind, series in df.iterrows():
        return_details.append(remove_nan(series.to_dict()))
    return return_details                      

def expand_group_review(details):
    """
    Extract details that are clustered together in a group.

    :param details: The details of the scoring element.
    :type details: dict
    """
    if "children" not in details:
        raise ValueError("group reviewer needs to provide a list of children under \"children\"")
    return_details = []
    for child in details["children"]:
        if "name" in child and "name" in details and details["name"] is not None:
            child["name"] = details["name"] + "-" + child["name"]
        if "prefix" in details and details["prefix"] is not None:
            if "prefix" in child:
                child["prefix"] = details["prefix"] + child["prefix"]
            if "field" in child:
                child["field"] = details["prefix"] + child["field"]
        return_details.append(child)
    return return_details

def expand_composite_review(details):
    """
    Extract details for a predefined composition of widgets.

    :param details: The details of the scoring element.
    :type details: dict
    """
    if details["type"] == "Criterion":
        value = None
        display = None
        tally = None
        liquid = None
        lis = None
        join = None
        prefix = details["prefix"]
        if "criterion" in details:
            value = details["criterion"]
        if "display" in details:
            display = details["display"]
        if "liquid" in details:
            liquid = details["liquid"]
        if "tally" in details:
            tally = details["tally"]
        if "list" in details:
            lis = details["list"]
        if "join" in details:
            liquid = details["join"]
        if "width" in details:
            width = details["width"]
        else:
            width = "800px"

        criterion = {
            "name": prefix + " Criterion",
            "type": "Markdown",
            "args": {
                "layout": {"width": width},
            }
        }
        if value is not None:
            criterion["args"]["value"] = value
        if display is not None:
            criterion["args"]["display"] = display
        if liquid is not None:
            criterion["args"]["liquid"] = liquid
        if tally is not None:
            criterion["args"]["tally"] = tally
        if join is not None:
            criterion["args"]["join"] = join
        if lis is not None:
            criterion["args"]["list"] = lis
        return [criterion]

    if details["type"] == "CriterionComment":
        criterion = json.loads(json.dumps(details))
        criterion["type"] = "Criterion"
        prefix = details["prefix"]

        if "width" in details:
            width = details["width"]
        else:
            width = "800px"
            
        comment = {
            "field": prefix + " Comment",
            "type": "Textarea",
            "args": {
                "value": "",
                "description": "Comment",
                "layout": {"width": width},
            }
        }
        return [criterion, comment]

    if details["type"] == "CriterionCommentDate":
        criterion = json.loads(json.dumps(details))
        criterion["type"] = "CriterionComment"
        prefix = details["prefix"]
        date = {
            "field": prefix + " Date",
            "type": "DatePicker",
            "args": {
                "description": "Date",
            }
        }
        return [criterion, date]


    if details["type"] == "CriterionCommentRedAmberGreen":
        criterioncomment = json.loads(json.dumps(details))
        criterioncomment["type"] = "CriterionComment"

        prefix = details["prefix"]
        expectation = {
            "field": prefix + " Traffic",
            "type": "Dropdown",
            "args": {
                "placeholder": "Traffic Signal",
                "options": [
                    "",
                    "Red",
                    "Amber",
                    "Green",
                ],
                "description": "Traffic Signal",
            }
        }
        return [criterioncomment, expectation]
    
    if details["type"] == "CriterionCommentRaisesMeetsLowers":
        criterioncomment = json.loads(json.dumps(details))
        criterioncomment["type"] = "CriterionComment"

        prefix = details["prefix"]
        expectation = {
            "field": prefix + " Expectation",
            "type": "Dropdown",
            "args": {
                "placeholder": "Against expectations",
                "options": [
                    "",
                    "Raises",
                    "Meets",
                    "Lowers",
                ],
                "description": "Expectation",
            }
        }
        return [criterioncomment, expectation]

    if details["type"] == "CriterionCommentRaisesMeetsLowersFlag":
        criterioncommentraisesmeetslowers = json.loads(json.dumps(details))
        criterioncommentraisesmeetslowers["type"] = "CriterionCommentRaisesMeetsLowers"

        prefix = details["prefix"]
        flag = {
            "field": prefix + " Flag",
            "type": "Flag",
            "args": {
                "value": False,
                "description": "Flag",
            }
        }
        return [criterioncommentraisesmeetslowers, flag]

    
    if details["type"] == "CriterionCommentScore":
        criterioncomment = json.loads(json.dumps(details))
        criterioncomment["type"] = "CriterionComment"
        if "width" in details:
            width = details["width"]
        else:
            width = "800px"

        prefix = details["prefix"]
        if "min" in details:
            minval = details["min"]
        else:
            minval = 0
        if "max" in details:
            maxval = details["max"]
        else:
            maxval = 10
        if "step" in details:
            step = details["step"]
        else:
            step = 1
        if "value" in details:
            value = details["value"]
        else:
            value = int(((maxval-minval)/2)/step)*step + minval

        slider = {
            "field": prefix + " Score",
            "type": "FloatSlider",
            "args": {
                "min": minval,
                "max": maxval,
                "step": step,
                "value": value,
                "description": "Score",
                "layout": {"width": width},
            }
        }
        return [criterioncomment, slider]
