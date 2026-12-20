FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml .
RUN mvn -q -B dependency:go-offline
COPY src ./src
RUN mvn -q -B -DskipTests package dependency:copy-dependencies -DincludeScope=runtime -DoutputDirectory=target/lib

FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /build/target/lib ./lib
COPY --from=build /build/target/classes ./classes
USER nobody
EXPOSE 8080
CMD ["java", "-cp", "classes:lib/*", "com.kohra.booking.BookingApplication"]
