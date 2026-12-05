// Copyright (C) 2026 Sartography
// SPDX-License-Identifier: LGPL-3.0-or-later
import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import org.kie.api.io.Resource;
import org.kie.dmn.core.internal.utils.DMNRuntimeBuilder;
import org.kie.internal.io.ResourceFactory;

class CollectReference {
    public static void main(String[] args) throws Exception {
        String namespace = "urn:spiff:test:scores";
        check(ResourceFactory.newFileResource(args[0]), namespace, "Scores", 4, List.of(new BigDecimal("2"), new BigDecimal("9")), false);
        var branch = List.of(List.of(new BigDecimal("4")));
        check(ResourceFactory.newFileResource(args[1]), "urn:review", "Review", 4, List.of(Map.of("left", branch, "right", branch)), false);
        var source = Files.readString(Path.of(args[0]));
        var first = source.replace("COLLECT", "FIRST");
        check(model(first), namespace, "Scores", 4, new BigDecimal("2"), false);
        var unique = source.replace(" hitPolicy=\"COLLECT\"", "");
        check(model(unique), namespace, "Scores", 4, null, true);
        check(model(unique), namespace, "Scores", 2, new BigDecimal("2"), false);
        check(model(unique), namespace, "Scores", 0, null, false);
        var defaults = unique.replace("name=\"score\" typeRef=\"number\"/>",
            "name=\"score\" typeRef=\"number\"><defaultOutputEntry><text>7</text></defaultOutputEntry></output>");
        check(model(defaults), namespace, "Scores", 0, new BigDecimal("7"), false);
    }

    private static Resource model(String xml) {
        return ResourceFactory.newReaderResource(new java.io.StringReader(xml)).setSourcePath("scores.dmn");
    }

    private static void check(Resource resource, String namespace, String name, int rating, Object expected, boolean overlap) {
        var runtime = DMNRuntimeBuilder.fromDefaults().buildConfiguration()
            .fromResources(List.of(resource)).getOrElseThrow(IllegalStateException::new);
        var model = runtime.getModel(namespace, name);
        if (model.hasErrors()) throw new AssertionError(model.getMessages());
        var input = runtime.newContext();
        input.set("rating", BigDecimal.valueOf(rating));
        var result = runtime.evaluateById(model, input, "scores");
        if (result.hasErrors() != overlap) throw new AssertionError(result.getMessages());
        if (overlap && result.getMessages().stream().noneMatch(m -> m.getText().contains("UNIQUE"))) {
            throw new AssertionError(result.getMessages());
        }
        var value = result.getDecisionResultByName("Scores").getResult();
        boolean matches = expected instanceof List<?> rows && value instanceof List<?> actual
            ? rows.size() == actual.size() && rows.stream().allMatch(row ->
                Collections.frequency(rows, row) == Collections.frequency(actual, row))
            : Objects.equals(expected, value);
        if (!matches) {
            throw new AssertionError(value);
        }
    }
}
