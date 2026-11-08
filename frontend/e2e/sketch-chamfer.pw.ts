import { expect, test } from "@playwright/test";
import { beginCornerSketch } from "./sketchCornerFlow";

for (const reversed of [false, true]) {
  test(`shared-endpoint chamfer ${reversed ? "reversed lines" : "rectangle"} preserves a real 788mm³ solid`, async ({ page }) => {
    const basename = reversed ? "chamfer-reversed" : "chamfer-rectangle";
    const ctx = await beginCornerSketch(page, reversed ? "P9.5 反向直线倒角" : "P9.5 矩形倒角");
    await expect(ctx.toolbar.getByRole("button", { name: "倒角", exact: true })).toBeDisabled();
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
    await ctx.tool("倒角");
    const firstDistance = page.getByLabel(`直线 ${reversed ? 2 : 1} 退让`, { exact: true });
    const secondDistance = page.getByLabel(`直线 ${reversed ? 1 : 2} 退让`, { exact: true });
    await firstDistance.fill(reversed ? "3" : "2"); await secondDistance.fill(reversed ? "2" : "3");
    if (!reversed) {
      await secondDistance.press("Escape");
      await expect(ctx.dialog).toBeVisible();
      await expect(ctx.toolbar.getByRole("button", { name: "选择 / 拖动", exact: true })).toHaveAttribute("aria-pressed", "true");
      expect((await ctx.solve(`${basename}-escape`)).input).toEqual(original.input);
      await ctx.tool("倒角");
      for (const [invalid, feedback] of [["0", "有限数"], ["20", "小于对应直线长度"], ["", "有限数"]]) {
        await firstDistance.fill(invalid);
        await page.getByRole("button", { name: "创建倒角", exact: true }).click();
        await expect(page.locator(".sketch-canvas-panel").getByRole("alert")).toContainText(feedback);
        expect((await ctx.solve(`${basename}-invalid-${invalid || "empty"}`)).input).toEqual(original.input);
      }
      await firstDistance.fill("2"); await secondDistance.fill("3");
      const wait = page.waitForEvent("dialog"), action = page.getByRole("button", { name: "创建倒角", exact: true }).click();
      const confirmation = await wait;
      expect(confirmation.message()).toContain(`移除 ${removed.length} 条关联约束`);
      await confirmation.dismiss(); await action;
      expect((await ctx.solve(`${basename}-cancelled`)).input).toEqual(original.input);
    }
    const wait = page.waitForEvent("dialog"), action = page.getByRole("button", { name: "创建倒角", exact: true }).click();
    const confirmation = await wait;
    expect(confirmation.message()).toContain(`移除 ${removed.length} 条关联约束`);
    await confirmation.accept(); await action;
    await expect(ctx.toolbar.getByRole("button", { name: "选择 / 拖动", exact: true })).toHaveAttribute("aria-pressed", "true");
    const edited = await ctx.solve(`${basename}-edited`);
    expect(edited.input.entities).toHaveLength(5);
    expect(edited.input.entities.slice(0, 4).map((entity) => entity.entity_id)).toEqual(original.input.entities.map((entity) => entity.entity_id));
    expect(edited.input.entities.slice(2, 4)).toEqual(original.input.entities.slice(2, 4));
    expect(edited.input.constraints).toEqual(kept);
    expect(edited.input.entities[0]).toEqual({ ...original.input.entities[0], [reversed ? "start" : "end"]: [18, 0] });
    expect(edited.input.entities[1]).toEqual({ ...original.input.entities[1], [reversed ? "end" : "start"]: [20, 3] });
    const connector = edited.input.entities[4];
    expect(connector).toMatchObject({ type: "line", construction: false, start: reversed ? [20, 3] : [18, 0], end: reversed ? [18, 0] : [20, 3] });
    expect(sourceIds).not.toContain(connector.entity_id);
    expect(edited.input.constraints.every((constraint) => !sourceIds.some((id) => constraint.entity_ids.includes(id)))).toBe(true);
    for (const index of [1, 2, 5]) await ctx.fix(index);
    const closed = await ctx.solve(`${basename}-closed`);
    expect(closed.preview.report).toMatchObject({ degrees_of_freedom: 0, closed_wire_count: 1 });
    const project = await ctx.finish(788, 1, basename);
    expect(project.sketches[0].entities.map((entity) => entity.entity_id)).toEqual(edited.input.entities.map((entity) => entity.entity_id));
    for (const axis of [0, 1, 2]) {
      expect(project.geometry!.bounding_box.min[axis]).toBeCloseTo(0, 6);
      expect(project.geometry!.bounding_box.max[axis]).toBeCloseTo([20, 10, 4][axis], 6);
    }
  });
}
