// Copyright (C) 2026 Sartography
// SPDX-License-Identifier: LGPL-3.0-or-later
import java.math.BigDecimal;
import java.util.List;
import org.kie.dmn.core.internal.utils.DMNRuntimeBuilder;
import org.kie.internal.io.ResourceFactory;

class CollectReference {
    public static void main(String[] args) {
        var resource = ResourceFactory.newFileResource(args[0]);
        var runtime = DMNRuntimeBuilder.fromDefaults().buildConfiguration()
            .fromResources(List.of(resource)).getOrElseThrow(IllegalStateException::new);
        var model = runtime.getModel("urn:spiff:test:scores", "Scores");
        if (model.hasErrors()) throw new AssertionError(model.getMessages());
        var input = runtime.newContext();
        input.set("rating", new BigDecimal("4"));
        var result = runtime.evaluateAll(model, input);
        if (result.hasErrors()) throw new AssertionError(result.getMessages());
        var value = result.getDecisionResultByName("Scores").getResult();
        if (!List.of(new BigDecimal("2"), new BigDecimal("9")).equals(value)) {
            throw new AssertionError(value);
        }
    }
}
