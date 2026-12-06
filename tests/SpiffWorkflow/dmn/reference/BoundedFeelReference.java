// Copyright (C) 2026 Sartography
// SPDX-License-Identifier: LGPL-3.0-or-later
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.List;
import java.util.Map;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.module.SimpleModule;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.ser.std.ToStringSerializer;
import org.kie.dmn.core.internal.utils.DMNRuntimeBuilder;
import org.kie.internal.io.ResourceFactory;

class BoundedFeelReference {
    public static void main(String[] args) throws Exception {
        var dates = new SimpleModule().addSerializer(LocalDate.class, ToStringSerializer.instance);
        var json = new ObjectMapper().registerModule(dates).enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS);
        var inputs = new TypeReference<Map<String, Object>>() {};
        int count = 0;
        for (var group : json.readTree(System.in)) {
            var resource = ResourceFactory.newByteArrayResource(group.get("xml").asText().getBytes(StandardCharsets.UTF_8));
            var runtime = DMNRuntimeBuilder.fromDefaults().buildConfiguration()
                .fromResources(List.of(resource)).getOrElseThrow(IllegalStateException::new);
            var model = runtime.getModels().get(0);
            if (model.hasErrors()) throw new AssertionError(model.getMessages());
            for (var row : group.get("cases")) {
                var name = row.get("name").asText();
                var input = runtime.newContext();
                json.convertValue(row.get("input"), inputs).forEach(input::set);
                var id = group.get("decision").asText();
                var result = runtime.evaluateById(model, input, id);
                var error = row.has("kie_error") ? row.get("kie_error") : row.get("error");
                if (error != null) {
                    var message = error.asText();
                    if (!result.hasErrors() || result.getMessages().stream().noneMatch(m -> m.getText().contains(message))) {
                        throw new AssertionError(name + ": expected " + message + ", got " + result.getMessages());
                    }
                    count++;
                    continue;
                }
                if (result.hasErrors()) throw new AssertionError(name + ": " + result.getMessages());
                JsonNode actual = json.valueToTree(result.getDecisionResultById(id).getResult());
                var expected = row.has("kie_expected") ? row.get("kie_expected") : row.get("expected");
                if (!matches(actual, expected, group.path("unordered").asBoolean())) {
                    throw new AssertionError(name + ": expected " + expected + ", got " + actual);
                }
                count++;
            }
        }
        if (count == 0) throw new AssertionError("No decision cases");
        System.out.println(count + " decision cases passed");
    }

    private static boolean matches(JsonNode actual, JsonNode expected, boolean unordered) {
        if (unordered && actual instanceof ArrayNode rows && expected.isArray()) {
            var remaining = rows.deepCopy();
            for (var row : expected) {
                int i = 0;
                while (i < remaining.size() && !row.equals(BoundedFeelReference::compare, remaining.get(i))) i++;
                if (i == remaining.size()) return false;
                remaining.remove(i);
            }
            return remaining.isEmpty();
        }
        return expected.equals(BoundedFeelReference::compare, actual);
    }

    private static int compare(JsonNode left, JsonNode right) {
        if (left.isNumber() && right.isNumber()) return left.decimalValue().compareTo(right.decimalValue());
        return left.equals(right) ? 0 : 1;
    }
}
