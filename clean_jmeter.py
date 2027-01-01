
import xml.etree.ElementTree as ET
import hashlib
from pathlib import Path

# INPUT AND OUTPUT
input_file = Path("input") / "tvt-recording.jmx"
output_file = Path("output") / "tvt-recording-cleaned.jmx"

# SETTINGS
REMOVE_HEADER_MANAGERS = True
ADD_RESPONSE_ASSERTIONS = True
REMOVE_RANDOM_TIMERS = True
REMOVE_DUPLICATE_REQUESTS = True
RENAME_SAMPLERS = True
KEEP_ONLY_API_REQUESTS = True


def get_sampler_name(sampler):
    """Get the last URL path segment."""

    for prop in sampler.findall(".//stringProp"):
        if prop.get("name") == "HTTPSampler.path":
            path = prop.text or ""
            path = path.split("?")[0].rstrip("/")

            if path:
                return path.split("/")[-1]

    return sampler.get("testname", "HTTP Request")

def get_request_signature(sampler):
    """Generate a unique signature for an HTTP request."""

    properties = {}

    for prop in sampler.iter("stringProp"):
        properties[prop.get("name")] = prop.text or ""

    method = properties.get("HTTPSampler.method", "GET")
    domain = properties.get("HTTPSampler.domain", "")
    port = properties.get("HTTPSampler.port", "")
    protocol = properties.get("HTTPSampler.protocol", "http")
    path = properties.get("HTTPSampler.path", "")
    body = properties.get("Argument.value", "")

    signature = (
        method,
        protocol,
        domain,
        port,
        path,
        body
    )

    return hashlib.sha256(
        repr(signature).encode("utf-8")
    ).hexdigest()

def create_response_assertion():
    """Create an assertion for successful HTTP 2xx responses."""

    assertion = ET.Element(
        "ResponseAssertion",
        {
            "guiclass": "AssertionGui",
            "testclass": "ResponseAssertion",
            "testname": "Assert HTTP 200",
            "enabled": "true"
        }
    )

    patterns = ET.SubElement(
        assertion,
        "collectionProp",
        {"name": "Asserion.test_strings"}
    )

    ET.SubElement(
        patterns,
        "stringProp",
        {"name": "1"}
    ).text = "200"

    ET.SubElement(
        assertion,
        "stringProp",
        {"name": "Assertion.custom_message"}
    ).text = "Expected a successful HTTP 2xx response"

    ET.SubElement(
        assertion,
        "stringProp",
        {"name": "Assertion.test_field"}
    ).text = "Assertion.response_code"

    ET.SubElement(
        assertion,
        "boolProp",
        {"name": "Assertion.assume_success"}
    ).text = "false"

    ET.SubElement(
        assertion,
        "intProp",
        {"name": "Assertion.test_type"}
    ).text = "2"

    return assertion


def process_hash_tree(hash_tree, stats, seen_requests):
    """Process JMeter elements and their associated hashTrees."""

    children = list(hash_tree)
    index = 0

    while index < len(children):

        element = children[index]

        child_tree = (
            children[index + 1]
            if index + 1 < len(children)
            and children[index + 1].tag == "hashTree"
            else None
        )

        # Remove unwanted elements
        remove_element = (
            REMOVE_RANDOM_TIMERS
            and element.tag == "UniformRandomTimer"
        )

        if REMOVE_HEADER_MANAGERS and element.tag == "HeaderManager":
            remove_element = True

        if remove_element:
            hash_tree.remove(element)

            if child_tree is not None:
                hash_tree.remove(child_tree)

            if element.tag == "UniformRandomTimer":
                stats["timers_removed"] += 1
            else:
                stats["headers_removed"] += 1

            children = list(hash_tree)
            continue

        # Rename HTTP Request samplers
        if element.tag in ("HTTPSamplerProxy", "HTTPSampler"):

            stats["requests_found"] += 1

            if RENAME_SAMPLERS:
                element.set("testname", get_sampler_name(element))
                stats["renamed"] += 1

            # Add Response Assertion
            if ADD_RESPONSE_ASSERTIONS and child_tree is not None:

                existing = child_tree.findall("ResponseAssertion")

                if not existing:
                    child_tree.append(create_response_assertion())
                    child_tree.append(ET.Element("hashTree"))
                    stats["assertions_added"] += 1

            if REMOVE_DUPLICATE_REQUESTS:

                signature = get_request_signature(element)

                if signature in seen_requests:
                    hash_tree.remove(element)

                    if child_tree is not None:
                        hash_tree.remove(child_tree)

                    stats["duplicates_removed"] += 1

                    children = list(hash_tree)
                    continue

                seen_requests.add(signature)

            if KEEP_ONLY_API_REQUESTS:
                path = ""

                for prop in element.findall(".//stringProp"):
                    if prop.get("name") == "HTTPSampler.path":
                        path = prop.text or ""
                        break

                if not path.startswith("api/"):
                    hash_tree.remove(element)

                    if child_tree is not None:
                        hash_tree.remove(child_tree)

                    stats["non_api_removed"] += 1
                    children = list(hash_tree)
                    continue

        # Process nested elements
        if child_tree is not None:
            process_hash_tree(child_tree, stats, seen_requests)

        index += 2 if child_tree is not None else 1


# Load JMX
tree = ET.parse(input_file)
root = tree.getroot()

stats = {
    "requests_found": 0,
    "renamed": 0,
    "timers_removed": 0,
    "headers_removed": 0,
    "assertions_added": 0,
    "duplicates_removed": 0,
    "non_api_removed": 0,
}

# Find the main JMeter hashTree
main_tree = root.find("hashTree")

if main_tree is None:
    raise ValueError("Invalid JMX file: Main hashTree not found.")

process_hash_tree(main_tree, stats, set())

# Save cleaned JMX
ET.indent(tree, space="  ")
tree.write(output_file, encoding="UTF-8", xml_declaration=True)

print("\nJMeter cleanup completed!")
print(f"Output: {output_file}")
print(f"HTTP Requests found: {stats['requests_found']}")
print(f"Samplers renamed: {stats['renamed']}")
print(f"Random Timers removed: {stats['timers_removed']}")
print(f"Header Managers removed: {stats['headers_removed']}")
print(f"Assertions added: {stats['assertions_added']}")
print(f"Duplicate requests removed: {stats['duplicates_removed']}")
