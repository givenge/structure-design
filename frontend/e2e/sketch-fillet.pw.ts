import { expect, test } from "@playwright/test";
import { arcGeometry, pointDistance } from "../src/sketchGeometry";
import { beginCornerSketch } from "./sketchCornerFlow";

for (const reversed of [false, true]) {
  test(`shared-endpoint fillet ${reversed ? "reversed lines" : "rectangle"} preserves the real R2 corner`, async ({ page }) => {
    const basename = reversed ? "fillet-reversed" : "fillet-rectangle";
    const ctx = await beginCornerSketch(page, reversed ? "P9.5 反向直线圆角" : "P9.5 矩形圆角");
    await expect(ctx.toolbar.getByRole("button", { name: "圆角", exact: true })).toBeDisabled();
    await page.getByLabel("捕捉", { exact: true }).uncheck();
    if (reversed) {
      await ctx.tool("画直线");
      for (const [start, end] of [[[20, 0], [0, 0]], [[20, 10], [20, 0]], [[20, 10], [0, 10]], [[0, 10], [0, 0]]]) {
        await ctx.clickAt(start[0], start[1]); await ctx.clickAt(end[0], end[1]);
      }
    } else {
      await ctx.tool("画矩形"); await ctx.clickAt(0, 0); await ctx.clickAt(20, 10);
    }
    for (const index of [1, 2, 3, 4]) await ctx.fix(index);
    const original = await ctx.solve(`${basename}-source`);
    const sourceIds = original.input.entities.slice(0, 2).map((entity) => entity.entity_id);
    const removed = original.input.constraints.filter((constraint) => constraint.entity_ids.some((id) => sourceIds.includes(id)));
    const kept = original.input.constraints.filter((constraint) => !removed.includes(constraint));
    await ctx.select(reversed ? [2, 1] : [1, 2]);
    await ctx.tool("圆角");
    const radius = page.getByLabel("圆角半径", { exact: true });
    await radius.fill("2");
    if (!reversed) {
      await radius.press("Escape");
      await expect(ctx.dialog).toBeVisible();
      await expect(ctx.toolbar.getByRole("button", { name: "选择 / 拖动", exact: true })).toHaveAttribute("aria-pressed", "true");
      expect((await ctx.solve(`${basename}-escape`)).input).toEqual(original.input);
      await ctx.tool("圆角");
      for (const [invalid, feedback] of [["0", "有限数"], ["20", "小于对应直线长度"], ["", "有限数"]]) {
        await radius.fill(invalid);
        await page.getByRole("button", { name: "创建圆角", exact: true }).click();
        await expect(page.locator(".sketch-canvas-panel").getByRole("alert")).toContainText(feedback);
        expect((await ctx.solve(`${basename}-invalid-${invalid || "empty"}`)).input).toEqual(original.input);
      }
      await radius.fill("2");
      const wait = page.waitForEvent("dialog"), action = page.getByRole("button", { name: "创建圆角", exact: true }).click();
      const confirmation = await wait;
      expect(confirmation.message()).toContain(`移除 ${removed.length} 条关联约束`);
      await confirmation.dismiss(); await action;
      expect((await ctx.solve(`${basename}-cancelled`)).input).toEqual(original.input);
    }
    const wait = page.waitForEvent("dialog"), action = page.getByRole("button", { name: "创建圆角", exact: true }).click();
    const confirmation = await wait;
    expect(confirmation.message()).toContain(`移除 ${removed.length} 条关联约束`);
    await confirmation.accept(); await action;
    await expect(ctx.toolbar.getByRole("button", { name: "选择 / 拖动", exact: true })).toHaveAttribute("aria-pressed", "true");
    const edited = await ctx.solve(`${basename}-edited`);
    expect(edited.input.entities).toHaveLength(5);
    expect(edited.input.entities.slice(0, 4).map((entity) => entity.entity_id)).toEqual(original.input.entities.map((entity) => entity.entity_id));
    expect(edited.input.entities.slice(2, 4)).toEqual(original.input.entities.slice(2, 4));
    expect(edited.input.constraints).toEqual(kept);
    const first = edited.input.entities[0], second = edited.input.entities[1], connector = edited.input.entities[4];
    const sourceFirst = original.input.entities[0], sourceSecond = original.input.entities[1];
    expect(first).toMatchObject({ type: "line" }); expect(second).toMatchObject({ type: "line" });
    if (first.type !== "line" || second.type !== "line" || connector.type !== "arc" || sourceFirst.type !== "line" || sourceSecond.type !== "line") throw new Error("Expected two lines and a fillet arc");
    const firstEnd = reversed ? "start" : "end", secondEnd = reversed ? "end" : "start";
    expect(pointDistance(first[firstEnd], [18, 0])).toBeLessThan(1e-10);
    expect(pointDistance(second[secondEnd], [20, 2])).toBeLessThan(1e-10);
    expect(first[firstEnd === "start" ? "end" : "start"]).toEqual(sourceFirst[firstEnd === "start" ? "end" : "start"]);
    expect(second[secondEnd === "start" ? "end" : "start"]).toEqual(sourceSecond[secondEnd === "start" ? "end" : "start"]);
    expect(connector.construction).toBe(false); expect(sourceIds).not.toContain(connector.entity_id);
    expect(connector.start).toEqual(reversed ? second[secondEnd] : first[firstEnd]);
    expect(connector.end).toEqual(reversed ? first[firstEnd] : second[secondEnd]);
    const geometry = arcGeometry(connector)!;
    expect(pointDistance(geometry.center, [18, 2])).toBeLessThan(1e-10);
    expect(geometry.radius).toBeCloseTo(2, 10); expect(Math.abs(geometry.sweep)).toBeCloseTo(Math.PI / 2, 10);
    for (const index of [1, 2]) await ctx.fix(index);
    await ctx.fix(5, "圆弧");
    const closed = await ctx.solve(`${basename}-closed`);
    expect(closed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
    const project = await ctx.finish(784 + 4 * Math.PI, 1, basename);
    expect(project.sketches[0].entities.map((entity) => entity.entity_id)).toEqual(edited.input.entities.map((entity) => entity.entity_id));
    for (const axis of [0, 1, 2]) {
      expect(project.geometry!.bounding_box.min[axis]).toBeCloseTo(0, 6);
      expect(project.geometry!.bounding_box.max[axis]).toBeCloseTo([20, 10, 4][axis], 6);
    }
  });
}
