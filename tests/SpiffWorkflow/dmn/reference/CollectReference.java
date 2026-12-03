// Copyright (C) 2026 Sartography
// SPDX-License-Identifier: LGPL-3.0-or-later
import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import org.kie.dmn.core.internal.utils.DMNRuntimeBuilder;
import org.kie.internal.io.ResourceFactory;

class CollectReference {
    public static void main(String[] args) {
        check(args[0], "urn:spiff:test:scores", "Scores", List.of(new BigDecimal("2"), new BigDecimal("9")));
        var branch = List.of(List.of(new BigDecimal("4")));
        check(args[1], "urn:review", "Review", List.of(Map.of("left", branch, "right", branch)));
    }

    private static void check(String file, String namespace, String name, List<?> expected) {
        var resource = ResourceFactory.newFileResource(file);
        var runtime = DMNRuntimeBuilder.fromDefaults().buildConfiguration()
            .fromResources(List.of(resource)).getOrElseThrow(IllegalStateException::new);
        var model = runtime.getModel(namespace, name);
        if (model.hasErrors()) throw new AssertionError(model.getMessages());
        var input = runtime.newContext();
        input.set("rating", new BigDecimal("4"));
        var result = runtime.evaluateById(model, input, "scores");
        if (result.hasErrors()) throw new AssertionError(result.getMessages());
        var value = result.getDecisionResultByName("Scores").getResult();
        if (!expected.equals(value)) {
            throw new AssertionError(value);
        }
    }
}
