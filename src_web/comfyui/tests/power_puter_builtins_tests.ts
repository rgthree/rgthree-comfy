import type {LGraphNode} from "@comfyorg/frontend";

import {NodeTypesString} from "../constants";
import {ComfyUITestEnvironment} from "../testing/comfyui_env";
import {describe, should, beforeEach, afterEach, expect, describeRun} from "../testing/runner.js";
import {pasteImageToLoadImageNode, PNG_1x1, PNG_1x2, PNG_2x1} from "../testing/utils_test.js";
import {setPowerPuterValue} from "./power_puter_tests.js";
import {rgthree} from "../rgthree.js";

const env = new ComfyUITestEnvironment();

describe("TestPowerPuterBuiltins", async () => {
  let powerPuter!: LGraphNode;
  let displayAny!: LGraphNode;

  function expectCode(code: string, label?: string) {
    setPowerPuterValue(powerPuter, "STRING", code);
    return expect(
      new Promise(async (r) => {
        await env.queuePrompt();
        r(displayAny.widgets![0]!.value);
      }),
      label == null ? code : label,
    );
  }

  await beforeEach(async () => {
    rgthree.logger.mute("No serialized node found in workflow.");
    rgthree.logger.mute("fired before prompt was made.");
    await env.clear();
    powerPuter = await env.addNode(NodeTypesString.POWER_PUTER);
    displayAny = await env.addNode(NodeTypesString.DISPLAY_ANY);
    powerPuter.connect(0, displayAny, 0);
    await env.wait();
  });

  await afterEach(async () => {
    rgthree.logger.unmute("No serialized node found in workflow.");
    rgthree.logger.unmute("fired before prompt was made.");
  });

  await should("handle round ints", async () => {
    await expectCode(`round(4.2)`).toBe("4");
    await expectCode(`round(4.49)`).toBe("4");
    await expectCode(`round(4.50)`).toBe("4"); // Note, python rounds to even number on split
    await expectCode(`round(4.51)`).toBe("5");
    await expectCode(`round(4.8)`).toBe("5");
    await expectCode(`round(5.2)`).toBe("5");
    await expectCode(`round(5.49)`).toBe("5");
    await expectCode(`round(5.50)`).toBe("6");
    await expectCode(`round(5.51)`).toBe("6");
    await expectCode(`round(5.8)`).toBe("6");
  });

  await should("handle round precision", async () => {
    await expectCode(`round(4.2, 0)`).toBe("4.0");
    await expectCode(`round(4.2, 1)`).toBe("4.2");
    await expectCode(`round(4.26, 1)`).toBe("4.3");
    await expectCode(`round(4.2684756, 4)`).toBe("4.2685");
  });

  await should("handle ceil & floor", async () => {
    await expectCode(`ceil(4.2)`).toBe("5");
    await expectCode(`floor(4.8)`).toBe("4");
  });

  await should("handle sqrt", async () => {
    await expectCode(`sqrt(9)`).toBe("3.0");
    await expectCode(`sqrt(56*56)`).toBe("56.0");
    await expectCode(`sqrt(68.0625)`).toBe("8.25");
  });

  await should("handle min & max", async () => {
    await expectCode(`min(4,27,2.3,-5.6,0.3,1462,53)`).toBe("-5.6");
    await expectCode(`max(4,27,2.3,-5.6,0.3,1462,53)`).toBe("1462");
  });

  await should("handle re", async () => {
    await expectCode(`re(r'\\d+').sub('', 'h3ll0 w0rld')`).toBe("hll wrld");
  });

  await should("handle len", async () => {
    await expectCode(`len('hello')`).toBe("5");
    await expectCode(`len([1,2,3])`).toBe("3");
    await expectCode(`len((11,12,13,14))`).toBe("4");
  });

  await should("handle enumerate", async () => {
    await expectCode(
      `
      a = ["hello", "world", "foo", "bar"]
      r = ''
      for index, item in enumerate(a):
        r += f'{index}-{item},'
      return r
      `,
      "",
    ).toBe("0-hello,1-world,2-foo,3-bar,");
  });

  await should("handle range", async () => {
    await expectCode(
      `
      r = ''
      for i in range(5):
        r += f'{i},'
      return r
      `,
      "",
    ).toBe("0,1,2,3,4,");
    await expectCode(
      `
      r = ''
      for i in range(5, 11):
        r += f'{i},'
      return r
      `,
      "",
    ).toBe("5,6,7,8,9,10,");
    await expectCode(
      `
      r = ''
      for i in range(5, 11, 3):
        r += f'{i},'
      return r
      `,
      "",
    ).toBe("5,8,");
  });

  await should("handle now, strftime & datetime", async () => {
    await expectCode(`now()`).toMatch(/^\d\d\d\d-\d\d-\d\d \d\d:\d\d:\d\d\.\d+$/);
    await expectCode(`now('utc')`).toMatch(/^\d\d\d\d-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\+00:00$/);
    await expectCode(`datetime.datetime.now()`).toMatch(/^\d\d\d\d-\d\d-\d\d \d\d:\d\d:\d\d\.\d+$/);
    await expectCode(
      `
      d = datetime.date(2005, 7, 14)
      t = datetime.time(12, 30)
      datetime.datetime.combine(d, t)
      `,
      "",
    ).toBe("2005-07-14 12:30:00");
    await expectCode(`strftime("%A, %d. %B %Y %I:%M%p")`).toMatch(
      /^[A-Z][a-z]+?day, \d+. [A-Z][a-z]+? 20\d\d \d\d:\d\d[AP]M$/,
    );
    await expectCode(`now().strftime("%A, %d. %B %Y %I:%M%p")`).toMatch(
      /^[A-Z][a-z]+?day, \d+. [A-Z][a-z]+? 20\d\d \d\d:\d\d[AP]M$/,
    );
    await expectCode(
      `
      d = datetime.datetime.strptime("2025-10-31 23:59", "%Y-%m-%d %H:%M")
      d.strftime("%A, %d. %B %Y %I:%M%p")
      `,
      "",
    ).toBe("Friday, 31. October 2025 11:59PM");
  });

  await should("handle int, float, list & tuple", async () => {
    await expectCode(`int(34.67)`).toBe("34");
    await expectCode(`int('34')`).toBe("34");
    await expectCode(`type(int('34'))`).toBe("<class 'int'>");
    await expectCode(`int(True)`).toBe("1");
    await expectCode(`int(False)`).toBe("0");
    await expectCode(`int('34.67')`).toBe("34"); // Works because we cast to float first.

    await expectCode(`float(34.67)`).toBe("34.67");
    await expectCode(`float('34')`).toBe("34.0");
    await expectCode(`type(float('34'))`).toBe("<class 'float'>");
    await expectCode(`float(True)`).toBe("1.0");
    await expectCode(`float(False)`).toBe("0.0");
    await expectCode(`float('34.67')`).toBe("34.67");

    await expectCode(`bool(1)`).toBe("True");
    await expectCode(`bool([1])`).toBe("True");
    await expectCode(`bool(0)`).toBe("False");
    await expectCode(`bool([])`).toBe("False");

    await expectCode(`list((1,2))`).toMatchJson("[1,2]");
    await expectCode(`list('cat')`).toMatchJson('["c","a","t"]');

    await expectCode(`tuple([1,2])`).toBe("(1, 2)");
    await expectCode(`tuple('cat')`).toBe("('c', 'a', 't')");
  });

  await should("handle dir", async () => {
    await expectCode(`type(dir('test'))`).toBe("<class 'list'>");
  });

  await should("handle type", async () => {
    await expectCode(`type(int('34'))`).toBe("<class 'int'>");
    await expectCode(`type(type(int('34')))`).toBe("<class 'str'>");
  });

  await should("handle print", async () => {
    await expectCode(`print('hi')`).toBe("None"); // Just testing no exception
  });

  await should("handle sha264", async () => {
    await expectCode(`sha264('test')`).toBe(
      "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    );
  });

  await should("handle purge_vram", async () => {
    await expectCode(`print('hi')`).toBe("None"); // Just testing no exception
  });

  await should("handle random", async () => {
    await expectCode(`random.int(2,4)`).toBeOneOf(["2", "3", "4"]);
    await expectCode(`random.choice(['a','b','c'])`).toBeOneOf(["a", "b", "c"]);
    await expectCode(`random.choice(('a','b','c'))`).toBeOneOf(["a", "b", "c"]);
    await expectCode(`
      random.seed(42)
      random.int(1,1000)
    `).toBe("655");
  });

  await should("handle node", async () => {
    await expectCode(`node(1)`).toPass((v) => {
      const json = JSON.parse(v);
      return (
        json["id"] == "1" &&
        json["inputs"]["code"] == "node(1)" &&
        json["class_type"] === "Power Puter (rgthree)"
      );
    });
  });

  await should("handle nodes", async () => {
    await expectCode(`nodes()`).toPass((v) => {
      const json = JSON.parse(v);
      return (
        json[0]["id"] == "1" &&
        json[0]["class_type"] === "Power Puter (rgthree)" &&
        json[1]["id"] == "2" &&
        json[1]["class_type"] === "Display Any (rgthree)"
      );
    });
  });

  await should("handle input_node", async () => {
    const latentNodeA = await env.addNode("EmptyLatentImage");
    latentNodeA.connect(0, powerPuter, 0);
    await env.wait();
    await expectCode(`input_node(a)`).toPass((v) => {
      const json = JSON.parse(v);
      return json["id"] == "3" && json["class_type"] === "EmptyLatentImage";
    });
  });

  await should("handle batch", async () => {
    const latentNodeA = await env.addNode("EmptyLatentImage");
    latentNodeA.connect(0, powerPuter, 0);
    const latentNodeB = await env.addNode("EmptyLatentImage");
    latentNodeB.connect(0, powerPuter, 1);
    await env.wait();
    await expectCode(
      `
      bat=batch(a,b)
      count, _, h, w = bat.samples.shape
      return count
    `,
      "",
    ).toBe(2);
  });

  await should("handle power lora loader, loras & triggers", async () => {
    const loraLoader = await env.addNode(NodeTypesString.POWER_LORA_LOADER);
    // Obviously, this is specific to the local runner.
    loraLoader.addLoraByName("sdxl\\Art_Frahm.safetensors");
    await env.wait();
    await expectCode(`node(3).loras()`).toPass((v) => {
      const json = JSON.parse(v);
      return (
        json.length == 1 &&
        json[0]["name"] == "sdxl\\Art_Frahm.safetensors" &&
        json[0]["strength"] === 1
      );
    });
    await expectCode(`node(3).triggers()`).toPass((v) => {
      const json = JSON.parse(v);
      return json.length == 1 && json[0] === "1950s ";
    });
  });
});
