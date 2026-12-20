package com.kohra.booking.http;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import com.kohra.booking.exception.BookingException;
import com.kohra.booking.logging.StructuredLog;
import com.kohra.booking.model.*;
import com.kohra.booking.repository.BookingRepository;
import io.javalin.Javalin;
import io.javalin.json.JavalinJackson;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.List;
import java.util.Map;

public class BookingServer {

    public static final String SERVICE_TOKEN_HEADER = "X-Kohra-Service-Token";

    public record GuestIdsRequest(List<String> guestIds) {}

    public static ObjectMapper createObjectMapper() {
        ObjectMapper mapper = new ObjectMapper();
        mapper.registerModule(new JavaTimeModule());
        mapper.disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS);
        return mapper;
    }

    /** Development settings: no service token, any origin. */
    public static Javalin createApp(BookingRepository repository) {
        return createApp(repository, new ServiceSettings(Map.of()));
    }

    public static Javalin createApp(BookingRepository repository, ServiceSettings settings) {
        ObjectMapper mapper = createObjectMapper();
        Javalin app = Javalin.create(config -> {
            config.jsonMapper(new JavalinJackson(mapper, false));
            List<String> origins = settings.allowedOrigins();
            if (!origins.isEmpty()) {
                config.bundledPlugins.enableCors(cors -> cors.addRule(it ->
                        it.allowHost(origins.getFirst(), origins.subList(1, origins.size()).toArray(String[]::new))));
            } else if (!settings.production()) {
                config.bundledPlugins.enableCors(cors -> cors.addRule(it -> it.anyHost()));
            }
        });

        byte[] serviceToken = settings.serviceToken().getBytes(StandardCharsets.UTF_8);
        app.before("/api/*", ctx -> {
            if (serviceToken.length == 0 || "OPTIONS".equals(ctx.method().name())) {
                return;
            }
            String presented = ctx.header(SERVICE_TOKEN_HEADER);
            if (presented == null
                    || !MessageDigest.isEqual(serviceToken, presented.getBytes(StandardCharsets.UTF_8))) {
                throw new BookingException("UNAUTHENTICATED", 401, "Missing or invalid service token");
            }
        });
        app.after(ctx -> StructuredLog.request(
                ctx.method().name(), ctx.path(), ctx.statusCode(), ctx.header("X-Correlation-Id")));

        app.exception(BookingException.class, (ex, ctx) -> {
            ctx.status(ex.getHttpStatus()).json(Map.of(
                    "errorCode", ex.getErrorCode(),
                    "message", ex.getMessage()
            ));
        });

        app.get("/health", ctx -> ctx.json(Map.of(
                "status", "ok",
                "service", "kohra-booking-service"
        )));

        app.post("/api/sample-data/load", ctx -> ctx.json(repository.loadSampleData()));

        app.get("/api/state", ctx -> ctx.json(repository.getStateSnapshot()));

        app.get("/api/trains/{trainId}", ctx -> {
            String trainId = ctx.pathParam("trainId");
            Train train = repository.getTrain(trainId)
                    .orElseThrow(() -> new BookingException("TRAIN_NOT_FOUND", 404, "Train not found: " + trainId));
            ctx.json(train);
        });

        app.get("/api/trains/{trainId}/guests", ctx -> {
            String trainId = ctx.pathParam("trainId");
            ctx.json(repository.getGuestsByTrain(trainId));
        });

        app.post("/api/allocations/by-guests", ctx -> {
            GuestIdsRequest req = ctx.bodyAsClass(GuestIdsRequest.class);
            List<String> ids = req != null && req.guestIds() != null ? req.guestIds() : List.of();
            ctx.json(repository.getAllocationsForGuests(ids));
        });

        app.post("/api/bookings/allocate", ctx -> {
            AllocateSeatsRequest req = ctx.bodyAsClass(AllocateSeatsRequest.class);
            Allocation created = repository.allocateSeats(req);
            ctx.status(201).json(created);
        });

        app.delete("/api/bookings/{allocationId}", ctx -> {
            repository.releaseAllocation(ctx.pathParam("allocationId"));
            ctx.status(204);
        });

        app.post("/api/events/ingest", ctx -> {
            DisruptionEventRequest req = ctx.bodyAsClass(DisruptionEventRequest.class);
            ctx.json(repository.ingestDisruptionEvent(req));
        });

        app.post("/api/proposals", ctx -> {
            Proposal proposal = ctx.bodyAsClass(Proposal.class);
            Proposal saved = repository.saveProposal(proposal);
            ctx.status(201).json(saved);
        });

        app.get("/api/proposals", ctx -> ctx.json(repository.listProposals()));

        app.get("/api/proposals/{proposalId}", ctx -> {
            String proposalId = ctx.pathParam("proposalId");
            Proposal proposal = repository.getProposal(proposalId)
                    .orElseThrow(() -> new BookingException("PROPOSAL_NOT_FOUND", 404, "Proposal not found: " + proposalId));
            ctx.json(proposal);
        });

        app.post("/api/proposals/{proposalId}/approve", ctx -> {
            HostDecisionRequest req = ctx.bodyAsClass(HostDecisionRequest.class);
            ctx.json(repository.approveProposal(ctx.pathParam("proposalId"), req));
        });

        app.post("/api/proposals/{proposalId}/reject", ctx -> {
            HostDecisionRequest req = ctx.bodyAsClass(HostDecisionRequest.class);
            ctx.json(repository.rejectProposal(ctx.pathParam("proposalId"), req));
        });

        app.post("/api/proposals/{proposalId}/commit", ctx -> {
            CommitProposalRequest req = ctx.bodyAsClass(CommitProposalRequest.class);
            ctx.json(repository.commitApprovedProposal(ctx.pathParam("proposalId"), req));
        });

        app.post("/api/proposals/{proposalId}/expire", ctx ->
                ctx.json(repository.expireProposal(ctx.pathParam("proposalId"))));

        // The token can resume a paused approval workflow, so it is kept out of every proposal response
        app.put("/api/proposals/{proposalId}/task-token", ctx -> {
            repository.saveTaskToken(ctx.pathParam("proposalId"), ctx.bodyAsClass(TaskTokenRequest.class).taskToken());
            ctx.status(204);
        });

        app.get("/api/proposals/{proposalId}/task-token", ctx -> {
            String proposalId = ctx.pathParam("proposalId");
            ctx.json(new TaskTokenRequest(repository.getTaskToken(proposalId)
                    .orElseThrow(() -> new BookingException("TASK_TOKEN_NOT_FOUND", 404,
                            "No approval workflow is waiting on " + proposalId))));
        });

        app.put("/api/disruption-sessions/{eventId}", ctx -> {
            DisruptionSession session = ctx.bodyAsClass(DisruptionSession.class);
            if (!ctx.pathParam("eventId").equals(session.eventId())) {
                throw new BookingException("INVALID_SESSION", 400, "eventId in path and body must match");
            }
            ctx.json(repository.saveDisruptionSession(session));
        });

        app.get("/api/disruption-sessions", ctx -> ctx.json(repository.listDisruptionSessions()));

        app.get("/api/disruption-sessions/{eventId}", ctx -> {
            String eventId = ctx.pathParam("eventId");
            ctx.json(repository.getDisruptionSession(eventId)
                    .orElseThrow(() -> new BookingException("SESSION_NOT_FOUND", 404, "No disruption session: " + eventId)));
        });

        app.post("/api/audit", ctx -> {
            AuditEvent event = ctx.bodyAsClass(AuditEvent.class);
            repository.recordAuditEvent(event);
            ctx.status(201).json(event);
        });

        app.get("/api/audit", ctx -> ctx.json(repository.listAuditEvents()));

        return app;
    }
}
